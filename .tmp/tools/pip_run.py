# -*- coding: utf-8 -*-
"""临时包装：让 pip 的临时目录用普通权限创建（Python 3.12 mkdtemp 在受限令牌下不可写）。

只影响本进程内的 tempfile.mkdtemp；不改任何系统文件。
用法：.venv\\Scripts\\python.exe .tmp\\tools\\pip_run.py install ...
"""
import os
import sys
import tempfile

_orig = tempfile.mkdtemp


def mkdtemp(suffix=None, prefix=None, dir=None):
    suffix = "" if suffix is None else suffix
    prefix = tempfile.gettempprefix() if prefix is None else prefix
    dir = tempfile.gettempdir() if dir is None else dir
    for _ in range(10000):
        name = os.path.join(dir, prefix + next(tempfile._get_candidate_names()) + suffix)
        try:
            os.makedirs(name)
            return name
        except FileExistsError:
            continue
    raise FileExistsError("mkdtemp: 无法创建唯一临时目录")


tempfile.mkdtemp = mkdtemp

from pip._internal.cli.main import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
