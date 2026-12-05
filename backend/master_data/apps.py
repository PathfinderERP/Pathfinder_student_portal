from django.apps import AppConfig


class MasterDataConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'master_data'

    def ready(self):
        import os
        import sys
        import threading
        import time

        if any(cmd in sys.argv for cmd in ['runserver', 'run_all', 'gunicorn']):
            if 'runserver' in sys.argv and os.environ.get('RUN_MAIN') != 'true':
                return

            def _warm_master_data():
                time.sleep(3)
                try:
                    from types import SimpleNamespace
                    from rest_framework.test import APIRequestFactory, force_authenticate
                    from django.core.cache import cache
                    from master_data.views import (
                        SessionViewSet, ClassLevelViewSet, SubjectViewSet, ExamTypeViewSet,
                        TargetExamViewSet, ExamDetailViewSet, MasterSectionViewSet,
                        ChapterViewSet, TopicViewSet, LibraryItemViewSet, SolutionItemViewSet,
                        NoticeViewSet, LiveClassViewSet, VideoViewSet, PenPaperTestViewSet,
                        HomeworkViewSet,
                    )

                    factory = APIRequestFactory()
                    admin_stub = SimpleNamespace(
                        is_authenticated=True,
                        is_staff=True,
                        is_superuser=True,
                        user_type='superadmin',
                        target_exam_id=None,
                        target_exam=None,
                        class_level_id=None,
                        class_level=None,
                        session_id=None,
                        session=None,
                    )

                    warm_targets = [
                        SessionViewSet, ClassLevelViewSet, SubjectViewSet, ExamTypeViewSet,
                        TargetExamViewSet, ExamDetailViewSet, MasterSectionViewSet,
                        ChapterViewSet, TopicViewSet, LibraryItemViewSet, SolutionItemViewSet,
                        NoticeViewSet, LiveClassViewSet, VideoViewSet, PenPaperTestViewSet,
                        HomeworkViewSet,
                    ]

                    warmed = 0
                    for cls in warm_targets:
                        try:
                            req = factory.get('/')
                            force_authenticate(req, user=admin_stub)
                            view_fn = cls.as_view({'get': 'list'})
                            view_fn(req)
                            warmed += 1
                        except Exception as inner_e:
                            print(f"[STARTUP] MasterData warm error ({cls.__name__}): {inner_e}")

                    print(f"[STARTUP] Master Data & Content caches warmed ({warmed} refreshed).")
                except Exception as e:
                    print(f"[STARTUP] MasterData warm-up error: {e}")

            t = threading.Thread(target=_warm_master_data, daemon=True)
            t.start()
