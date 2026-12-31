"""The files of the program itself, for every package. Run: copy_program.py <folder>   (it is replaced)"""
import os
import shutil
import sys

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# folder: the kinds of files that belong to the program
CONTENT = {"": ("ffrec.py", "LICENSE"), "systems": (".py",), "languages": (".py", ".po"), "qt": (".py", ".png"), "qt/ui": (".ui",), "models": (".rnnn",)}


def copy_program(target):
    shutil.rmtree(target, ignore_errors=True)
    for folder, ends in CONTENT.items():
        os.makedirs(os.path.join(target, folder), exist_ok=True)
        for name in sorted(os.listdir(os.path.join(PROJECT, folder))):
            if name.endswith(ends) and os.path.isfile(os.path.join(PROJECT, folder, name)):
                shutil.copy2(os.path.join(PROJECT, folder, name), os.path.join(target, folder))


if __name__ == "__main__":
    copy_program(sys.argv[1])
