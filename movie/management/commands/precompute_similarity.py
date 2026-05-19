import time
from django.core.management.base import BaseCommand
from movie.models import Movie, Content_similarity
from movie.recommend.content_based import ContentBasedFilter


class Command(BaseCommand):
    help = '预计算电影内容相似度并存储到数据库'

    def add_arguments(self, parser):
        parser.add_argument(
            '--top-k', type=int, default=10,
            help='每部电影保留的最近邻数量（默认10）'
        )
        parser.add_argument(
            '--batch-size', type=int, default=100,
            help='每批处理的电影数量（默认100）'
        )
        parser.add_argument(
            '--clear', action='store_true',
            help='清空已有数据后重新计算'
        )

    def handle(self, *args, **options):
        top_k = options['top_k']
        batch_size = options['batch_size']
        clear = options['clear']

        if clear:
            self.stdout.write('清空已有内容相似度数据...')
            Content_similarity.objects.all().delete()
            self.stdout.write(self.style.SUCCESS('已清空'))

        total_movies = Movie.objects.count()
        self.stdout.write(f'共 {total_movies} 部电影需要计算，每部保留 top-{top_k} 相似电影')

        content_filter = ContentBasedFilter()
        start_time = time.time()

        # 分批处理
        processed = 0
        created = 0
        movie_ids = list(Movie.objects.values_list('id', flat=True))

        for i in range(0, len(movie_ids), batch_size):
            batch_ids = movie_ids[i:i + batch_size]
            movies = Movie.objects.filter(id__in=batch_ids).prefetch_related('genre')

            for movie in movies:
                # 检查是否已计算
                if Content_similarity.objects.filter(movie_source_id=movie.id).exists():
                    processed += 1
                    continue

                # 获取同类型候选电影（减少计算量）
                genre_ids = movie.genre.all().values_list('id', flat=True)
                candidate_ids = Movie.objects.filter(
                    genre__id__in=genre_ids
                ).exclude(id=movie.id).values_list('id', flat=True).distinct()

                candidates = Movie.objects.filter(id__in=candidate_ids).prefetch_related('genre')

                # 计算相似度
                scored = []
                for candidate in candidates:
                    sim = content_filter.compute_similarity(movie, candidate)
                    if sim > 0:
                        scored.append((candidate, sim))

                # 取 top-k
                scored.sort(key=lambda x: -x[1])
                top_items = scored[:top_k]

                # 批量创建
                objs = [
                    Content_similarity(
                        movie_source=movie,
                        movie_target=sim_movie,
                        similarity=sim_val
                    )
                    for sim_movie, sim_val in top_items
                ]
                Content_similarity.objects.bulk_create(objs)
                created += len(objs)
                processed += 1

            elapsed = time.time() - start_time
            self.stdout.write(
                f'进度: {processed}/{total_movies} '
                f'({processed * 100 / total_movies:.1f}%) '
                f'已创建 {created} 条相似度记录 '
                f'耗时 {elapsed:.1f}s'
            )

        total_time = time.time() - start_time
        self.stdout.write(self.style.SUCCESS(
            f'完成！共处理 {processed} 部电影，'
            f'创建 {created} 条相似度记录，'
            f'总耗时 {total_time:.1f}s'
        ))
