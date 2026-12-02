from lessons.sessions import get_lesson
from listening.sessions import list_lesson_listens


def list_review_rounds(materials, listening, lesson_id):
    lesson = get_lesson(materials, lesson_id)
    return [session.view() for session in list_lesson_listens(listening, lesson.lesson_id)]
