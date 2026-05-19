import requests
from django.conf import settings
from django.core.cache import cache

# TMDB API 配置
TMDB_API_KEY = getattr(settings, 'TMDB_API_KEY', '6cfca6437ededd094614ed5638e38842')
TMDB_BASE_URL = "https://api.tmdb.org/3"
TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p"

# 缓存时间（秒）
CACHE_TIMEOUT = 3600  # 1小时

def get_upcoming(page=1, language="zh-CN", region="CN"):
    """
    获取即将上映的电影

    Args:
        page: 页码
        language: 语言
        region: 地区

    Returns:
        dict: 电影列表数据
    """
    cache_key = f"tmdb_upcoming_{page}_{language}_{region}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    try:
        url = f"{TMDB_BASE_URL}/movie/upcoming"
        params = {
            "api_key": TMDB_API_KEY,
            "language": language,
            "page": page,
            "region": region
        }
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()

        # 处理数据
        for movie in data.get('results', []):
            if movie.get('poster_path'):
                movie['poster_url'] = f"{TMDB_IMAGE_BASE}/w500{movie['poster_path']}"
            else:
                movie['poster_url'] = None
            if movie.get('backdrop_path'):
                movie['backdrop_url'] = f"{TMDB_IMAGE_BASE}/w1280{movie['backdrop_path']}"
            else:
                movie['backdrop_url'] = None

        cache.set(cache_key, data, CACHE_TIMEOUT)
        return data
    except requests.RequestException as e:
        print(f"TMDB API Error: {e}")
        return {"results": [], "error": str(e)}


def get_popular(page=1, language="zh-CN"):
    """
    获取热门电影

    Args:
        page: 页码
        language: 语言

    Returns:
        dict: 电影列表数据
    """
    cache_key = f"tmdb_popular_{page}_{language}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    try:
        url = f"{TMDB_BASE_URL}/movie/popular"
        params = {
            "api_key": TMDB_API_KEY,
            "language": language,
            "page": page
        }
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()

        for movie in data.get('results', []):
            if movie.get('poster_path'):
                movie['poster_url'] = f"{TMDB_IMAGE_BASE}/w500{movie['poster_path']}"
            else:
                movie['poster_url'] = None

        cache.set(cache_key, data, CACHE_TIMEOUT)
        return data
    except requests.RequestException as e:
        print(f"TMDB API Error: {e}")
        return {"results": [], "error": str(e)}


def get_movie_details(tmdb_id, language="zh-CN"):
    """
    获取电影详情

    Args:
        tmdb_id: TMDB 电影ID
        language: 语言

    Returns:
        dict: 电影详情数据
    """
    cache_key = f"tmdb_movie_{tmdb_id}_{language}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    try:
        url = f"{TMDB_BASE_URL}/movie/{tmdb_id}"
        params = {
            "api_key": TMDB_API_KEY,
            "language": language,
            "append_to_response": "credits,videos,images,recommendations"
        }
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()

        # 处理图片URL
        if data.get('poster_path'):
            data['poster_url'] = f"{TMDB_IMAGE_BASE}/w500{data['poster_path']}"
        if data.get('backdrop_path'):
            data['backdrop_url'] = f"{TMDB_IMAGE_BASE}/w1280{data['backdrop_path']}"

        # 处理演员信息
        if 'credits' in data and 'cast' in data['credits']:
            for cast in data['credits']['cast'][:10]:
                if cast.get('profile_path'):
                    cast['profile_url'] = f"{TMDB_IMAGE_BASE}/w185{cast['profile_path']}"

        cache.set(cache_key, data, CACHE_TIMEOUT)
        return data
    except requests.RequestException as e:
        print(f"TMDB API Error: {e}")
        return {"error": str(e)}


def get_movie_videos(tmdb_id, language="zh-CN"):
    """
    获取电影预告片

    Args:
        tmdb_id: TMDB 电影ID
        language: 语言

    Returns:
        list: 视频列表
    """
    cache_key = f"tmdb_videos_{tmdb_id}_{language}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    try:
        # 先尝试获取中文预告片
        url = f"{TMDB_BASE_URL}/movie/{tmdb_id}/videos"
        params = {
            "api_key": TMDB_API_KEY,
            "language": language
        }
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()

        videos = data.get('results', [])

        # 如果没有中文预告片，获取英文预告片
        if not videos and language != "en-US":
            params["language"] = "en-US"
            response = requests.get(url, params=params, timeout=10)
            response.raise_for_status()
            data = response.json()
            videos = data.get('results', [])

        # 处理视频数据，添加YouTube链接
        for video in videos:
            if video.get('site') == 'YouTube':
                video['youtube_url'] = f"https://www.youtube.com/watch?v={video['key']}"
                video['youtube_embed'] = f"https://www.youtube.com/embed/{video['key']}"
                # 使用 Bilibili 作为备用（如果有）
                video['bilibili_search'] = f"https://search.bilibili.com/all?keyword={video.get('name', '')}"

        cache.set(cache_key, videos, CACHE_TIMEOUT)
        return videos
    except requests.RequestException as e:
        print(f"TMDB API Error: {e}")
        return []


def search_movie(query, page=1, language="zh-CN"):
    """
    搜索电影

    Args:
        query: 搜索关键词
        page: 页码
        language: 语言

    Returns:
        dict: 搜索结果
    """
    try:
        url = f"{TMDB_BASE_URL}/search/movie"
        params = {
            "api_key": TMDB_API_KEY,
            "query": query,
            "language": language,
            "page": page
        }
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()

        for movie in data.get('results', []):
            if movie.get('poster_path'):
                movie['poster_url'] = f"{TMDB_IMAGE_BASE}/w500{movie['poster_path']}"
            else:
                movie['poster_url'] = None

        return data
    except requests.RequestException as e:
        print(f"TMDB API Error: {e}")
        return {"results": [], "error": str(e)}


def get_genres(language="zh-CN"):
    """
    获取电影类型列表

    Args:
        language: 语言

    Returns:
        list: 类型列表
    """
    cache_key = f"tmdb_genres_{language}"
    cached = cache.get(cache_key)
    if cached:
        return cached

    try:
        url = f"{TMDB_BASE_URL}/genre/movie/list"
        params = {
            "api_key": TMDB_API_KEY,
            "language": language
        }
        response = requests.get(url, params=params, timeout=10)
        response.raise_for_status()
        data = response.json()
        genres = data.get('genres', [])

        cache.set(cache_key, genres, CACHE_TIMEOUT * 24)  # 缓存24小时
        return genres
    except requests.RequestException as e:
        print(f"TMDB API Error: {e}")
        return []
