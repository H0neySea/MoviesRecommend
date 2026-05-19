import time
from collections import defaultdict

from movie.models import Movie, Movie_rating

from .collaborative import CollaborativeFilter
from .content_based import ContentBasedFilter
from .cold_start import ColdStartHandler
from .fusion import DynamicFusionModel


# 冷启动阈值：评分数 <= 5 视为稀疏用户
COLD_START_THRESHOLD = 5


class HybridRecommendationEngine:
    """混合推荐引擎：协同过滤 + 基于内容 + 冷启动处理 + 动态加权融合"""

    def __init__(self):
        self.cf = CollaborativeFilter()
        self.cb = ContentBasedFilter()
        self.cold_start = ColdStartHandler()
        self.fusion = DynamicFusionModel()

    def _get_user_rated_movies(self, user_id):
        """获取用户已评分的电影及分数

        Returns:
            (rating_count, {movie_id: score})
        """
        ratings = Movie_rating.objects.filter(user_id=user_id).values('movie_id', 'score')
        user_rated = {r['movie_id']: r['score'] for r in ratings}
        return len(user_rated), user_rated

    def recommend(self, user_id, top_n=10):
        """主推荐入口

        根据用户评分数量选择不同策略：
        - 0 评分：冷启动（热门 + 类型多样性）
        - 1-5 评分：冷启动（基于内容 + 类型热门填充）
        - 6+ 评分:动态加权融合(CF + CB)

        Args:
            user_id: 当前用户ID
            top_n: 推荐数量

        Returns:
            dict 包含 movies, algorithm_time, strategy, w_cf, w_cb, activity, concentration
        """
        start_time = time.time()

        rating_count, user_rated = self._get_user_rated_movies(user_id)

        if rating_count == 0:
            # 新用户冷启动
            movie_scores = self.cold_start.handle_new_user(top_n)
            strategy = 'cold_start_popularity'
            w_cf, w_cb, activity, concentration = 0.0, 1.0, 0.0, 0.0

        elif rating_count <= COLD_START_THRESHOLD:
            # 稀疏用户冷启动
            movie_scores = self.cold_start.handle_sparse_user(
                user_id, user_rated, top_n
            )
            strategy = 'cold_start_content'
            # 计算权重用于展示
            w_cf, w_cb, activity, concentration = self.fusion.compute_weights(
                rating_count, user_rated
            )

        else:
            # 动态加权融合
            cf_scores = self.cf.recommend(user_id, top_n=top_n * 3)
            cb_scores = self.cb.recommend_for_user(user_rated, top_n=top_n * 3)

            fused_scores, w_cf, w_cb, activity, concentration = self.fusion.fuse(
                cf_scores, cb_scores, rating_count, user_rated
            )

            # 排序取 top_n
            sorted_scores = sorted(fused_scores.items(), key=lambda x: -x[1])[:top_n]
            movie_scores = dict(sorted_scores)

            # 判断策略细分
            if rating_count <= 20:
                strategy = 'hybrid_moderate'
            else:
                strategy = 'hybrid_rich'

        # 查询 Movie 对象
        if movie_scores:
            movie_ids = list(movie_scores.keys())
            movies_qs = Movie.objects.filter(id__in=movie_ids)
            movie_dict = {m.id: m for m in movies_qs}
            # 按推荐得分排序
            movies = [movie_dict[mid] for mid in movie_scores if mid in movie_dict]
        else:
            movies = []

        elapsed = time.time() - start_time
        algorithm_time = round(elapsed * 1000, 2)

        return {
            'movies': movies,
            'algorithm_time': algorithm_time,
            'strategy': strategy,
            'w_cf': round(w_cf, 3),
            'w_cb': round(w_cb, 3),
            'activity': round(activity, 3),
            'concentration': round(concentration, 3),
            'rating_count': rating_count,
        }
