from lessons.sessions import get_lesson
from release.store import list_lesson_releases


def list_handouts(materials, releases, lesson_id):
    lesson = get_lesson(materials, lesson_id)
    return list_lesson_releases(releases, lesson.lesson_id)
