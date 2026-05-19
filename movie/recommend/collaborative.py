from collections import defaultdict

from movie.models import Movie_rating, Movie_similarity


class CollaborativeFilter:
    """协同过滤模块：基于显著性加权的余弦相似度 User-Based CF + 预计算 Item-Based CF"""

    def __init__(self):
        self.K = 20  # 最相似用户数
        self.SIGNIFICANCE_THRESHOLD = 50  # 显著性权重阈值
        self.MIN_OVERLAP = 3  # 最小共同评分数，低于此值直接跳过

    def _load_rating_data(self):
        """加载所有评分数据，构建用户-电影评分字典和倒排索引"""
        all_ratings = Movie_rating.objects.values('user_id', 'movie_id', 'score')
        user_movie_scores = {}
        movie_user_scores = {}
        for r in all_ratings:
            uid, mid, score = r['user_id'], r['movie_id'], r['score']
            if uid not in user_movie_scores:
                user_movie_scores[uid] = {}
            user_movie_scores[uid][mid] = score
            if mid not in movie_user_scores:
                movie_user_scores[mid] = {}
            movie_user_scores[mid][uid] = score
        return user_movie_scores, movie_user_scores

    def user_based_recommend(self, cur_user_id, user_movie_scores, movie_user_scores, top_n=10):
        """User-Based 协同过滤推荐（优化版）

        1. 使用倒排索引统计共同评分数
        2. 预过滤共同评分 < MIN_OVERLAP 的用户
        3. 快速余弦计算
        """
        cur_ratings = user_movie_scores.get(cur_user_id, {})
        if not cur_ratings:
            return {}

        cur_rated = set(cur_ratings.keys())

        # 统计每个候选用户与当前用户的共同评分数
        overlap_count = defaultdict(int)
        for mid in cur_ratings:
            if mid in movie_user_scores:
                for uid in movie_user_scores[mid]:
                    if uid != cur_user_id:
                        overlap_count[uid] += 1

        # 预过滤：只保留共同评分 >= MIN_OVERLAP 的用户
        candidate_users = {
            uid for uid, count in overlap_count.items()
            if count >= self.MIN_OVERLAP
        }

        # 计算余弦相似度 + 显著性加权
        sig_threshold = self.SIGNIFICANCE_THRESHOLD
        user_sim = []
        cur_keys = set(cur_ratings.keys())

        for uid in candidate_users:
            other_ratings = user_movie_scores[uid]
            other_keys = set(other_ratings.keys())
            common = cur_keys & other_keys

            if not common:
                continue

            # 快速余弦相似度
            dot_product = 0.0
            for m in common:
                dot_product += cur_ratings[m] * other_ratings[m]

            if dot_product <= 0:
                continue

            norm_a = sum(cur_ratings[m] * cur_ratings[m] for m in common) ** 0.5
            norm_b = sum(other_ratings[m] * other_ratings[m] for m in common) ** 0.5

            if norm_a == 0 or norm_b == 0:
                continue

            similarity = dot_product / (norm_a * norm_b)

            # 显著性加权
            co_rated = len(common)
            weight = min(co_rated, sig_threshold) / sig_threshold
            similarity *= weight

            if similarity > 0:
                user_sim.append((uid, similarity))

        # 取最相似的K个用户
        user_sim.sort(key=lambda x: -x[1])
        top_k_users = user_sim[:self.K]

        # 加权推荐
        movie_scores = defaultdict(float)
        for uid, sim in top_k_users:
            for mid, score in user_movie_scores[uid].items():
                if mid not in cur_rated:
                    movie_scores[mid] += sim * score

        sorted_scores = sorted(movie_scores.items(), key=lambda x: -x[1])[:top_n]
        return dict(sorted_scores)

    def item_based_recommend(self, cur_user_id, user_movie_scores, top_n=10):
        """Item-Based 协同过滤推荐（一次性加载所有相似度数据）"""
        cur_ratings = user_movie_scores.get(cur_user_id, {})
        if not cur_ratings:
            return {}

        cur_rated = set(cur_ratings.keys())
        movie_scores = defaultdict(float)
        movie_sim_sums = defaultdict(float)

        # 批量加载所有相关相似度
        rated_movie_ids = list(cur_ratings.keys())
        all_sims = Movie_similarity.objects.filter(
            movie_source_id__in=rated_movie_ids
        ).values_list('movie_source_id', 'movie_target_id', 'similarity')

        for source_id, target_id, sim_val in all_sims:
            if target_id not in cur_rated and sim_val > 0:
                rating = cur_ratings[source_id]
                movie_scores[target_id] += sim_val * rating
                movie_sim_sums[target_id] += abs(sim_val)

        result = {}
        for mid, score in movie_scores.items():
            if movie_sim_sums[mid] > 0:
                result[mid] = score / movie_sim_sums[mid]

        sorted_scores = sorted(result.items(), key=lambda x: -x[1])[:top_n]
        return dict(sorted_scores)

    @staticmethod
    def _normalize(scores_dict):
        """Min-Max 归一化"""
        if not scores_dict:
            return {}
        vals = list(scores_dict.values())
        min_v, max_v = min(vals), max(vals)
        if max_v == min_v:
            return {k: 1.0 for k in scores_dict}
        return {k: (v - min_v) / (max_v - min_v) for k, v in scores_dict.items()}

    def recommend(self, cur_user_id, top_n=10):
        """混合协同过滤推荐（User-Based + Item-Based 平均）"""
        user_movie_scores, movie_user_scores = self._load_rating_data()
        cur_ratings = user_movie_scores.get(cur_user_id, {})
        if not cur_ratings:
            return {}

        ub_scores = self.user_based_recommend(
            cur_user_id, user_movie_scores, movie_user_scores, top_n=top_n * 3
        )
        ib_scores = self.item_based_recommend(
            cur_user_id, user_movie_scores, top_n=top_n * 3
        )

        ub_norm = self._normalize(ub_scores)
        ib_norm = self._normalize(ib_scores)

        all_candidates = set(ub_norm.keys()) | set(ib_norm.keys())
        cf_scores = {}
        for mid in all_candidates:
            cf_scores[mid] = (ub_norm.get(mid, 0.0) + ib_norm.get(mid, 0.0)) / 2.0

        sorted_scores = sorted(cf_scores.items(), key=lambda x: -x[1])[:top_n]
        return dict(sorted_scores)
