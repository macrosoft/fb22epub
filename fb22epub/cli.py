"""CLI-точка входа: python fb22epub.py / python -m fb22epub."""
import os
import sys

from .api import convert_fb2_to_epub

def main():
    """Точка входа CLI."""
    args = sys.argv[1:]
    cover_path = None
    positional = []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ('--cover', '-c'):
            i += 1
            if i >= len(args):
                print('Ошибка: после --cover нужен путь до файла обложки')
                sys.exit(1)
            cover_path = args[i]
        elif a.startswith('--cover='):
            cover_path = a.split('=', 1)[1]
        else:
            positional.append(a)
        i += 1

    if not positional:
        print('Использование: python fb22epub.py <input.fb2> [output.epub] [--cover cover.jpg]')
        print('  --cover, -c  путь к своей обложке (PNG, JPEG, WebP, AVIF, HEIC...)')
        sys.exit(1)

    input_path = positional[0]
    output_path = positional[1] if len(positional) > 1 else None

    if not os.path.exists(input_path):
        print(f'Ошибка: файл не найден: {input_path}')
        sys.exit(1)
    if cover_path and not os.path.isfile(cover_path):
        print(f'Ошибка: обложка не найдена: {cover_path}')
        sys.exit(1)

    try:
        result = convert_fb2_to_epub(input_path, output_path, cover_path=cover_path)
        print(f'Готово!')
    except Exception as e:
        print(f'Ошибка конвертации: {e}')
        import traceback
        traceback.print_exc()
        sys.exit(1)

