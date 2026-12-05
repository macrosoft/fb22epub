"""Общие утилиты: создание XHTML-элементов и сериализация XML.

Весь вывод строится через xml.etree.ElementTree: экранирование текста
и значений атрибутов обеспечивает сам ElementTree при сериализации,
ручное экранирование не нужно.
"""
from xml.etree import ElementTree as ET

from .constants import XHTML_NS

XML_DECLARATION = '<?xml version="1.0" encoding="UTF-8"?>'

# Неразрывный пробел (пустые строки, отступы)
NBSP = '\u00a0'


def x(tag, attrib=None, text=None):
    """Создать элемент пространства имён XHTML.

    Префикс тега виден только при сериализации: если для XHTML_NS
    зарегистрирован пустой префикс (см. serialize), тег выведется
    без префикса, как в обычном XHTML.
    """
    el = ET.Element(f'{{{XHTML_NS}}}{tag}')
    if attrib:
        el.attrib.update(attrib)
    if text is not None:
        el.text = text
    return el


def serialize(root, namespaces, doctype=None):
    """Сериализовать DOM в строку с XML-декларацией.

    ET.register_namespace глобален, поэтому префиксы пространств имён
    регистрируются непосредственно перед сериализацией каждого документа:
    XHTML-документы используют '' для XHTML_NS, OPF — '' для OPF_NS.
    """
    for prefix, uri in namespaces.items():
        ET.register_namespace(prefix, uri)
    parts = [XML_DECLARATION]
    if doctype:
        parts.append(doctype)
    parts.append(ET.tostring(root, encoding='unicode'))
    return '\n'.join(parts)