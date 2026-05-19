import math
import re
from collections import defaultdict

from movie.models import Movie, Content_similarity, Movie_similarity


class ContentBasedFilter:
    """基于内容的推荐过滤器，利用电影的类型、导演、演员、编剧、简介计算相似度"""

    # 特征权重
    WEIGHTS = {
        'genre': 0.35,
        'director': 0.20,
        'actor': 0.20,
        'writer': 0.10,
        'intro': 0.15,
    }

    # 停用词集合
    STOP_WORDS = frozenset({
        'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at',
        'to', 'for', 'of', 'with', 'by', 'from', 'is', 'it',
        'this', 'that', 'are', 'was', 'were', 'be', 'been',
        'has', 'have', 'had', 'do', 'does', 'did', 'will',
        'would', 'could', 'should', 'may', 'might', 'can',
        'not', 'no', 'nor', 'so', 'if', 'as', 'he', 'she',
        'they', 'we', 'you', 'his', 'her', 'their', 'its',
    })

    def __init__(self):
        self._all_genres = None

    def _get_all_genres(self):
        """获取所有类型名称列表（缓存）"""
        if self._all_genres is None:
            from movie.models import Genre
            self._all_genres = list(Genre.objects.values_list('name', flat=True))
        return self._all_genres

    @staticmethod
    def _jaccard_similarity(set_a, set_b):
        """计算两个集合的 Jaccard 相似度"""
        if not set_a and not set_b:
            return 0.0
        intersection = len(set_a & set_b)
        union = len(set_a | set_b)
        if union == 0:
            return 0.0
        return intersection / union

    @staticmethod
    def _parse_names(name_str):
        """解析逗号或竖线分隔的人名集合"""
        if not name_str:
            return set()
        names = name_str.replace('|', ',').split(',')
        return {n.strip().lower() for n in names if n.strip()}

    @staticmethod
    def _parse_words(text):
        """解析文本为词集合"""
        if not text:
            return set()
        words = re.findall(r'[a-zA-Z]+', text.lower())
        return {w for w in words if len(w) > 2 and w not in ContentBasedFilter.STOP_WORDS}

    def compute_similarity(self, movie_a, movie_b):
        """计算两部电影的内容相似度（加权综合）"""
        if movie_a.id == movie_b.id:
            return 1.0

        # 获取类型集合
        genres_a = getattr(movie_a, '_prefetched_genres', None) or set(
            movie_a.genre.all().values_list('name', flat=True)
        )
        genres_b = getattr(movie_b, '_prefetched_genres', None) or set(
            movie_b.genre.all().values_list('name', flat=True)
        )

        # 类型余弦相似度
        all_genres = self._get_all_genres()
        vec_a = [1 if g in genres_a else 0 for g in all_genres]
        vec_b = [1 if g in genres_b else 0 for g in all_genres]
        dot = sum(a * b for a, b in zip(vec_a, vec_b))
        norm_a = sum(a * a for a in vec_a) ** 0.5
        norm_b = sum(b * b for b in vec_b) ** 0.5
        sim_genre = dot / (norm_a * norm_b) if norm_a > 0 and norm_b > 0 else 0.0

        # 导演 Jaccard 相似度
        sim_director = self._jaccard_similarity(
            self._parse_names(movie_a.director),
            self._parse_names(movie_b.director)
        )

        # 演员 Jaccard 相似度
        sim_actor = self._jaccard_similarity(
            self._parse_names(movie_a.actors),
            self._parse_names(movie_b.actors)
        )

        # 编剧 Jaccard 相似度
        sim_writer = self._jaccard_similarity(
            self._parse_names(movie_a.writers),
            self._parse_names(movie_b.writers)
        )

        # 简介文本 Jaccard 相似度
        sim_intro = self._jaccard_similarity(
            self._parse_words(movie_a.intro),
            self._parse_words(movie_b.intro)
        )

        # 加权综合
        w = self.WEIGHTS
        return (
            w['genre'] * sim_genre
            + w['director'] * sim_director
            + w['actor'] * sim_actor
            + w['writer'] * sim_writer
            + w['intro'] * sim_intro
        )

    def get_similar_movies(self, movie, top_k=10):
        """获取与指定电影内容最相似的电影

        优先级：Content_similarity 预计算表 -> Movie_similarity 表 -> 实时计算
        """
        # 1. 尝试从内容相似度预计算表读取
        content_sims = Content_similarity.objects.filter(
            movie_source_id=movie.id
        ).values_list('movie_target_id', 'similarity').order_by('-similarity')[:top_k]

        if content_sims:
            movie_ids = [mid for mid, _ in content_sims]
            sim_map = {mid: sim for mid, sim in content_sims}
            movies = Movie.objects.filter(id__in=movie_ids)
            return [(m, sim_map[m.id]) for m in movies if m.id in sim_map]

        # 2. 回退到已有的 Movie_similarity 表（预计算的协同过滤相似度）
        movie_sims = Movie_similarity.objects.filter(
            movie_source_id=movie.id
        ).values_list('movie_target_id', 'similarity').order_by('-similarity')[:top_k]

        if movie_sims:
            movie_ids = [mid for mid, _ in movie_sims]
            sim_map = {mid: sim for mid, sim in movie_sims}
            movies = Movie.objects.filter(id__in=movie_ids)
            return [(m, sim_map[m.id]) for m in movies if m.id in sim_map]

        # 3. 最终回退：基于类型的简单推荐
        return self._genre_based_fallback(movie, top_k)

    def _genre_based_fallback(self, movie, top_k):
        """基于类型的简单回退推荐（仅用于无任何预计算数据的情况）"""
        genre_ids = movie.genre.all().values_list('id', flat=True)
        if not genre_ids:
            return []

        # 找同类型的电影，按评分人数排序取前 top_k
        candidates = (
            Movie.objects.filter(genre__id__in=genre_ids)
            .exclude(id=movie.id)
            .distinct()
            .annotate_rating_count()
            if hasattr(Movie, 'annotate_rating_count')
            else Movie.objects.filter(genre__id__in=genre_ids).exclude(id=movie.id).distinct()
        )[:top_k]

        # 用简单的类型重叠度作为相似度
        movie_genres = set(movie.genre.all().values_list('name', flat=True))
        result = []
        for c in candidates:
            c_genres = set(c.genre.all().values_list('name', flat=True))
            sim = len(movie_genres & c_genres) / len(movie_genres | c_genres) if (movie_genres | c_genres) else 0
            if sim > 0:
                result.append((c, sim))

        result.sort(key=lambda x: -x[1])
        return result[:top_k]

    def recommend_for_user(self, user_rated_movies, top_n=10):
        """基于用户已评分电影，推荐内容相似的电影

        当评分数量多时，只取评分最高的 MAX_SOURCE_MOVES 部电影作为源，
        并使用批量查询获取相似电影，避免逐条查询数据库。

        Args:
            user_rated_movies: dict {movie_id: score} 用户已评分的电影
            top_n: 推荐数量

        Returns:
            dict {movie_id: score} 推荐电影及得分
        """
        if not user_rated_movies:
            return {}

        rated_ids = set(user_rated_movies.keys())
        movie_scores = defaultdict(float)

        # 当评分过多时，只取评分最高的 MAX_SOURCE_MOVES 部作为源
        MAX_SOURCE_MOVIES = 50
        if len(user_rated_movies) > MAX_SOURCE_MOVIES:
            sorted_rated = sorted(user_rated_movies.items(), key=lambda x: -x[1])[:MAX_SOURCE_MOVIES]
            source_movies = dict(sorted_rated)
        else:
            source_movies = user_rated_movies

        source_ids = list(source_movies.keys())

        # 批量从 Content_similarity 或 Movie_similarity 获取相似电影
        # 先尝试 Content_similarity
        all_sims = Content_similarity.objects.filter(
            movie_source_id__in=source_ids
        ).values_list('movie_source_id', 'movie_target_id', 'similarity')

        if not all_sims:
            # 回退到 Movie_similarity
            all_sims = Movie_similarity.objects.filter(
                movie_source_id__in=source_ids
            ).values_list('movie_source_id', 'movie_target_id', 'similarity')

        # 按源电影分组，只保留 top_k
        source_top_sims = defaultdict(list)
        for source_id, target_id, sim_val in all_sims:
            source_top_sims[source_id].append((target_id, sim_val))

        # 对每个源电影按相似度排序，只取 top 20
        SIM_PER_SOURCE = 20
        for sid in source_top_sims:
            source_top_sims[sid].sort(key=lambda x: -x[1])
            source_top_sims[sid] = source_top_sims[sid][:SIM_PER_SOURCE]

        # 聚合得分
        for source_id, sim_list in source_top_sims.items():
            rating = source_movies.get(source_id, 0)
            if rating <= 0:
                continue
            for target_id, sim_val in sim_list:
                if target_id not in rated_ids and sim_val > 0:
                    movie_scores[target_id] += rating * sim_val

        # 如果通过批量查询没有结果（该用户评分的电影都不在相似度表中），回退到逐个查询
        if not movie_scores:
            return self._fallback_recommend(source_movies, rated_ids, top_n)

        sorted_scores = sorted(movie_scores.items(), key=lambda x: -x[1])[:top_n]
        return dict(sorted_scores)

    def _fallback_recommend(self, source_movies, rated_ids, top_n):
        """逐个查询相似电影（仅在批量查询无结果时使用）"""
        movie_scores = defaultdict(float)
        for movie_id, rating in source_movies.items():
            try:
                movie = Movie.objects.get(id=movie_id)
            except Movie.DoesNotExist:
                continue
            similar_movies = self.get_similar_movies(movie, top_k=20)
            for sim_movie, similarity in similar_movies:
                if sim_movie.id not in rated_ids:
                    movie_scores[sim_movie.id] += rating * similarity
        sorted_scores = sorted(movie_scores.items(), key=lambda x: -x[1])[:top_n]
        return dict(sorted_scores)
