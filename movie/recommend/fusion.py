import math
from collections import defaultdict, Counter

from movie.models import Movie


class DynamicFusionModel:
    """动态加权融合模型：根据用户行为特征自适应调整 CF 和 CB 的权重"""

    # 权重公式参数
    ALPHA = 0.6  # 活跃度权重系数
    BETA = 0.4   # 偏好集中度权重系数
    W_MIN = 0.1  # CF 权重下限
    W_MAX = 0.9  # CF 权重上限

    def compute_activity(self, rating_count):
        """计算用户活跃度

        活跃度 = min(rating_count / 50, 1.0)
        评分越多，CF 越可靠

        Args:
            rating_count: 用户评分总数

        Returns:
            float [0, 1]
        """
        return min(rating_count / 50.0, 1.0)

    def compute_concentration(self, user_rated_movies):
        """计算用户偏好集中度

        使用香农熵衡量用户评分电影类型的分散程度：
        - 集中度高（偏好集中）：CF 更有效（相似用户更好找）
        - 集中度低（偏好分散）：CB 更有效（可以探索更多内容）

        concentration = 1 - H / H_max

        Args:
            user_rated_movies: dict {movie_id: score} 用户已评分电影

        Returns:
            float [0, 1]
        """
        if not user_rated_movies:
            return 0.0

        # 统计各类型出现次数
        genre_counts = Counter()
        total = 0
        for movie_id in user_rated_movies:
            try:
                movie = Movie.objects.get(id=movie_id)
                genres = movie.genre.all().values_list('name', flat=True)
                for g in genres:
                    genre_counts[g] += 1
                    total += 1
            except Movie.DoesNotExist:
                continue

        if total == 0 or not genre_counts:
            return 0.0

        # 计算香农熵
        entropy = 0.0
        for count in genre_counts.values():
            p = count / total
            if p > 0:
                entropy -= p * math.log2(p)

        # 最大熵（均匀分布）
        num_genres = len(genre_counts)
        if num_genres <= 1:
            return 1.0
        max_entropy = math.log2(num_genres)

        # 集中度 = 1 - 熵归一化
        concentration = 1.0 - (entropy / max_entropy)
        return max(0.0, min(1.0, concentration))

    def compute_weights(self, rating_count, user_rated_movies):
        """计算动态权重

        w_cf = clamp(ALPHA * activity + BETA * concentration, W_MIN, W_MAX)
        w_cb = 1 - w_cf

        Args:
            rating_count: 用户评分总数
            user_rated_movies: dict {movie_id: score}

        Returns:
            (w_cf, w_cb, activity, concentration)
        """
        activity = self.compute_activity(rating_count)
        concentration = self.compute_concentration(user_rated_movies)

        w_cf = self.ALPHA * activity + self.BETA * concentration
        w_cf = max(self.W_MIN, min(self.W_MAX, w_cf))
        w_cb = 1.0 - w_cf

        return w_cf, w_cb, activity, concentration

    @staticmethod
    def normalize_scores(scores_dict):
        """Min-Max 归一化得分

        Args:
            scores_dict: dict {movie_id: score}

        Returns:
            dict {movie_id: normalized_score}
        """
        if not scores_dict:
            return {}
        vals = list(scores_dict.values())
        min_v, max_v = min(vals), max(vals)
        if max_v == min_v:
            return {k: 1.0 for k in scores_dict}
        return {k: (v - min_v) / (max_v - min_v) for k, v in scores_dict.items()}

    def fuse(self, cf_scores, cb_scores, rating_count, user_rated_movies):
        """融合 CF 和 CB 得分

        score_hybrid(m) = w_cf * normalize(score_cf(m)) + w_cb * normalize(score_cb(m))

        Args:
            cf_scores: dict {movie_id: score} 协同过滤得分
            cb_scores: dict {movie_id: score} 基于内容得分
            rating_count: 用户评分总数
            user_rated_movies: dict {movie_id: score}

        Returns:
            (fused_scores, w_cf, w_cb, activity, concentration)
            fused_scores: dict {movie_id: score}
        """
        w_cf, w_cb, activity, concentration = self.compute_weights(
            rating_count, user_rated_movies
        )

        # 归一化
        cf_norm = self.normalize_scores(cf_scores)
        cb_norm = self.normalize_scores(cb_scores)

        # 融合
        all_candidates = set(cf_norm.keys()) | set(cb_norm.keys())
        fused = {}
        for mid in all_candidates:
            cf_s = cf_norm.get(mid, 0.0)
            cb_s = cb_norm.get(mid, 0.0)
            fused[mid] = w_cf * cf_s + w_cb * cb_s

        return fused, w_cf, w_cb, activity, concentration
