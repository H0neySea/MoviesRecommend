import math
from collections import defaultdict, Counter

from django.db.models import Count, Avg

from movie.models import Movie, Movie_rating, Genre
from .content_based import ContentBasedFilter


class ColdStartHandler:
    """冷启动处理模块：针对新用户（0评分）和稀疏用户（1-5评分）"""

    def __init__(self):
        self.content_filter = ContentBasedFilter()

    def handle_new_user(self, top_n=10):
        """新用户冷启动：热门电影 + 类型多样性选择

        策略：
        1. 筛选评分人数 >= 10 且平均分 >= 3.5 的热门电影
        2. 贪心选择，优先选评分高的电影，但避免连续选择同类型电影
        3. 保证推荐结果涵盖多种类型

        Returns:
            dict {movie_id: score} 推荐电影及得分
        """
        # 查询热门优质电影
        popular_movies = (
            Movie.objects
            .annotate(
                rating_count=Count('movie_rating__score'),
                avg_score=Avg('movie_rating__score')
            )
            .filter(rating_count__gte=10, avg_score__gte=3.5)
            .order_by('-avg_score', '-rating_count')
        )

        # 贪心选择，保证类型多样性
        selected = []
        selected_genres = Counter()  # 已选电影中各类型出现次数

        for movie in popular_movies:
            if len(selected) >= top_n:
                break

            movie_genres = list(movie.genre.all().values_list('name', flat=True))
            # 计算该电影类型在已选中的最大重复次数
            max_repeat = max((selected_genres[g] for g in movie_genres), default=0)

            # 如果某类型已出现3次以上，跳过（保证多样性）
            if max_repeat >= 3:
                continue

            # 评分越高、评分人数越多，得分越高
            score = movie.avg_score * (1 + math.log1p(movie.rating_count) * 0.1)
            selected.append((movie.id, score))

            for g in movie_genres:
                selected_genres[g] += 1

        return dict(selected)

    def handle_sparse_user(self, cur_user_id, user_rated_movies, top_n=10):
        """稀疏用户冷启动：基于内容推荐 + 类型热门填充

        策略：
        - 70% 来自基于内容的推荐（根据已评分电影找相似电影）
        - 30% 来自用户偏好类型下的热门电影

        Args:
            cur_user_id: 当前用户ID
            user_rated_movies: dict {movie_id: score} 用户已评分电影
            top_n: 推荐数量

        Returns:
            dict {movie_id: score} 推荐电影及得分
        """
        content_n = max(1, int(top_n * 0.7))
        popular_n = top_n - content_n

        # 1. 基于内容推荐
        cb_scores = self.content_filter.recommend_for_user(user_rated_movies, top_n=content_n)

        # 2. 用户偏好类型下的热门电影
        preferred_genres = self._get_preferred_genres(cur_user_id, user_rated_movies)
        popular_scores = self._get_genre_popular_movies(
            preferred_genres, exclude_ids=set(user_rated_movies.keys()) | set(cb_scores.keys()),
            top_n=popular_n
        )

        # 合并
        combined = {}
        combined.update(cb_scores)
        combined.update(popular_scores)

        # 排序取 top_n
        sorted_scores = sorted(combined.items(), key=lambda x: -x[1])[:top_n]
        return dict(sorted_scores)

    def _get_preferred_genres(self, cur_user_id, user_rated_movies):
        """获取用户偏好的类型（按评分加权统计）"""
        genre_scores = defaultdict(float)

        for movie_id, score in user_rated_movies.items():
            try:
                movie = Movie.objects.get(id=movie_id)
                for genre in movie.genre.all():
                    genre_scores[genre.name] += score
            except Movie.DoesNotExist:
                continue

        # 按总评分排序
        sorted_genres = sorted(genre_scores.items(), key=lambda x: -x[1])
        # 取前3个偏好类型
        return [g for g, _ in sorted_genres[:3]]

    def _get_genre_popular_movies(self, genres, exclude_ids, top_n=3):
        """获取指定类型下的热门电影"""
        if not genres:
            return {}

        movies = (
            Movie.objects
            .filter(genre__name__in=genres)
            .annotate(
                rating_count=Count('movie_rating__score'),
                avg_score=Avg('movie_rating__score')
            )
            .filter(rating_count__gte=5, avg_score__gte=3.0)
            .exclude(id__in=exclude_ids)
            .order_by('-avg_score', '-rating_count')
        )

        result = {}
        for movie in movies[:top_n]:
            score = movie.avg_score * (1 + math.log1p(movie.rating_count) * 0.1)
            result[movie.id] = score

        return result

    def recommend(self, cur_user_id, rating_count, user_rated_movies, top_n=10):
        """冷启动推荐入口

        Args:
            cur_user_id: 当前用户ID
            rating_count: 用户评分数
            user_rated_movies: dict {movie_id: score} 用户已评分电影
            top_n: 推荐数量

        Returns:
            dict {movie_id: score} 推荐电影及得分
        """
        if rating_count == 0:
            return self.handle_new_user(top_n)
        else:
            return self.handle_sparse_user(cur_user_id, user_rated_movies, top_n)
