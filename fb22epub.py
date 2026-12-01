#!/usr/bin/env python3
"""Совместимая обертка для python fb22epub.py <input.fb2> [output.epub] [--cover img].

Реальная реализация теперь лежит в пакете fb22epub/ (см. README).
"""
from fb22epub.cli import main

if __name__ == '__main__':
    main()
