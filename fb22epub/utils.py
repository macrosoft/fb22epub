"""Общие утилиты: экранирование XML/HTML."""


def escape_attr(value):
    """XML-безопасное значение атрибута.

    Экранирует & < > " — текст в двойных кавычках атрибута остаётся валидным XML.
    Возвращает пустую строку для пустых/None значений.
    """
    if not value:
        return ''
    text = str(value)
    text = text.replace('&', '&amp;')
    text = text.replace('<', '&lt;')
    text = text.replace('>', '&gt;')
    text = text.replace('"', '&quot;')
    return text
