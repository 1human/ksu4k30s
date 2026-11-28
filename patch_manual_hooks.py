#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
给官方 LineageOS 4.19 内核源码打 BakaSU(ReSukiSU) 的 manual hook 补丁。
依据：https://bakasu.org/guide/manual-integrate.html  （4.19 属于 3.14+ / 4.19+ / 3.12+ 分支）

只改 4 个文件：
  fs/stat.c        ksu_handle_stat / ksu_handle_newfstat_ret (/ ksu_handle_fstat64_ret 占位)
  fs/exec.c        ksu_handle_execveat / ksu_handle_post_execveat
  fs/open.c        ksu_handle_faccessat
  kernel/reboot.c  ksu_handle_sys_reboot

setresuid / sys_read / input 三个钩子交给 CONFIG_KSU_MANUAL_HOOK_AUTO_* (LSM)，
所以不需要改 kernel/sys.c、fs/read_write.c、drivers/input/input.c。

用法: python3 patch_manual_hooks.py <kernel_dir>
幂等：重复运行不会重复插入。
"""

import os
import sys

ROOT = sys.argv[1] if len(sys.argv) > 1 else "kernel"


def read(path):
    with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def write(path, text):
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(text)


def idx(text, needle, start=0):
    i = text.find(needle, start)
    if i < 0:
        raise SystemExit("[patch] 找不到锚点: %r" % needle)
    return i


def before(text, i, ins):
    return text[:i] + ins + text[i:]


def after(text, i, ins):
    return text[:i] + ins + text[i:]


# --------------------------------------------------------------------------- #
# fs/stat.c
# --------------------------------------------------------------------------- #
p = os.path.join(ROOT, "fs/stat.c")
s = read(p)

EXTERN_STAT = (
    "\n#ifdef CONFIG_KSU_MANUAL_HOOK\n"
    "__attribute__((hot))\n"
    "extern int ksu_handle_stat(int *dfd, const char __user **filename_user,\n"
    "\t\t\t\tint *flags);\n"
    "extern void ksu_handle_newfstat_ret(unsigned int *fd, struct stat __user **statbuf_ptr);\n"
    "#if defined(__ARCH_WANT_STAT64) || defined(__ARCH_WANT_COMPAT_STAT64)\n"
    "extern void ksu_handle_fstat64_ret(unsigned long *fd, struct stat64 __user **statbuf_ptr);\n"
    "#endif\n"
    "#endif\n\n"
)

if "ksu_handle_stat" not in s:
    s = before(s, idx(s, "SYSCALL_DEFINE4(newfstatat,"), EXTERN_STAT)
    print("[patch] fs/stat.c: extern 声明已插入")

if "ksu_handle_stat(&dfd" not in s:
    i = idx(s, "SYSCALL_DEFINE4(newfstatat,")
    j = idx(s, "error = vfs_fstatat(dfd, filename, &stat, flag)", i)
    s = before(
        s,
        j,
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n\tksu_handle_stat(&dfd, &filename, &flag);\n#endif\n",
    )
    print("[patch] fs/stat.c: newfstatat -> ksu_handle_stat")

if "ksu_handle_newfstat_ret(&fd" not in s:
    i = idx(s, "SYSCALL_DEFINE2(newfstat,")
    j = idx(s, "\treturn error;", i)
    s = before(
        s,
        j,
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n\tksu_handle_newfstat_ret(&fd, &statbuf);\n#endif\n",
    )
    print("[patch] fs/stat.c: newfstat -> ksu_handle_newfstat_ret")

write(p, s)

# --------------------------------------------------------------------------- #
# fs/exec.c
# --------------------------------------------------------------------------- #
p = os.path.join(ROOT, "fs/exec.c")
s = read(p)

EXTERN_EXEC = (
    "\n#ifdef CONFIG_KSU_MANUAL_HOOK\n"
    "__attribute__((hot))\n"
    "extern int ksu_handle_execveat(int *fd, struct filename **filename_ptr,\n"
    "\t\t\t\tvoid *argv, void *envp, int *flags);\n"
    "__attribute__((hot))\n"
    "extern int ksu_handle_post_execveat(int *fd, struct filename **filename_ptr,\n"
    "\t\t\t\tvoid *argv, void *envp, int *flags, int *retval);\n"
    "#endif\n\n"
)

if "ksu_handle_execveat" not in s:
    s = before(s, idx(s, "static int do_execveat_common("), EXTERN_EXEC)
    print("[patch] fs/exec.c: extern 声明已插入")

if "ksu_handle_execveat(&fd" not in s:
    i = idx(s, "static int do_execveat_common(")
    j = idx(s, "int retval;", i) + len("int retval;")
    s = after(
        s,
        j,
        "\n\n#ifdef CONFIG_KSU_MANUAL_HOOK\n\tksu_handle_execveat(&fd, &filename, &argv, &envp, &flags);\n#endif",
    )
    print("[patch] fs/exec.c: do_execveat_common -> ksu_handle_execveat")

if "ksu_handle_post_execveat(&fd" not in s:
    i = idx(s, "out_ret:")
    j = idx(s, "putname(filename);", i)
    s = before(
        s,
        j,
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n\tksu_handle_post_execveat(&fd, &filename, &argv, &envp, &flags, &retval);\n#endif\n\n",
    )
    print("[patch] fs/exec.c: out_ret -> ksu_handle_post_execveat")

write(p, s)

# --------------------------------------------------------------------------- #
# fs/open.c
# --------------------------------------------------------------------------- #
p = os.path.join(ROOT, "fs/open.c")
s = read(p)

EXTERN_FACCESSAT = (
    "\n#ifdef CONFIG_KSU_MANUAL_HOOK\n"
    "__attribute__((hot))\n"
    "extern int ksu_handle_faccessat(int *dfd, const char __user **filename_user,\n"
    "\t\t\t\tint *mode, int *flags);\n"
    "#endif\n\n"
)

if "ksu_handle_faccessat" not in s:
    s = before(s, idx(s, "SYSCALL_DEFINE3(faccessat,"), EXTERN_FACCESSAT)
    print("[patch] fs/open.c: extern 声明已插入")

if "ksu_handle_faccessat(&dfd" not in s:
    i = idx(s, "SYSCALL_DEFINE3(faccessat,")
    anchor = "unsigned int lookup_flags = LOOKUP_FOLLOW;"
    j = idx(s, anchor, i) + len(anchor)
    s = after(
        s,
        j,
        "\n\n#ifdef CONFIG_KSU_MANUAL_HOOK\n\tksu_handle_faccessat(&dfd, &filename, &mode, NULL);\n#endif",
    )
    print("[patch] fs/open.c: faccessat -> ksu_handle_faccessat")

write(p, s)

# --------------------------------------------------------------------------- #
# kernel/reboot.c
# --------------------------------------------------------------------------- #
p = os.path.join(ROOT, "kernel/reboot.c")
s = read(p)

EXTERN_REBOOT = (
    "\n#ifdef CONFIG_KSU_MANUAL_HOOK\n"
    "extern int ksu_handle_sys_reboot(int magic1, int magic2, unsigned int cmd, void __user **arg);\n"
    "#endif\n\n"
)

if "ksu_handle_sys_reboot" not in s:
    s = before(s, idx(s, "SYSCALL_DEFINE4(reboot,"), EXTERN_REBOOT)
    print("[patch] kernel/reboot.c: extern 声明已插入")

if "ksu_handle_sys_reboot(magic1" not in s:
    i = idx(s, "SYSCALL_DEFINE4(reboot,")
    j = idx(s, "int ret = 0;", i) + len("int ret = 0;")
    s = after(
        s,
        j,
        "\n\n#ifdef CONFIG_KSU_MANUAL_HOOK\n\tksu_handle_sys_reboot(magic1, magic2, cmd, &arg);\n#endif",
    )
    print("[patch] kernel/reboot.c: reboot -> ksu_handle_sys_reboot")

write(p, s)

# --------------------------------------------------------------------------- #
# 校验：manual_hook_check.mk 需要的符号必须都在
# --------------------------------------------------------------------------- #
REQUIRED = {
    "fs/stat.c": ["ksu_handle_stat", "ksu_handle_newfstat_ret", "ksu_handle_fstat64_ret"],
    "fs/exec.c": ["ksu_handle_execveat"],
    "fs/open.c": ["ksu_handle_faccessat"],
    "kernel/reboot.c": ["ksu_handle_sys_reboot"],
}

missing = []
for f, syms in REQUIRED.items():
    txt = read(os.path.join(ROOT, f))
    for sym in syms:
        if sym not in txt:
            missing.append("%s: %s" % (f, sym))

if missing:
    print("[patch] 缺失符号: " + ", ".join(missing))
    sys.exit(1)

print("[patch] 全部 manual hook 检查符号已就位 ✔")
