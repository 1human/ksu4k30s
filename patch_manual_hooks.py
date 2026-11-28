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


def insert_block_before_line(text, needle, block, start=0):
    """在包含 needle 的那一行之前插入 block。返回新文本。"""
    i = idx(text, needle, start)
    ls = text.rfind("\n", 0, i) + 1
    return text[:ls] + block + text[ls:]


def insert_block_after_line(text, needle, block, start=0):
    """在包含 needle 的那一行之后插入 block。返回新文本。"""
    i = idx(text, needle, start)
    nl = text.find("\n", i)
    if nl < 0:
        nl = len(text) - 1
    return text[: nl + 1] + block + text[nl + 1:]


# --------------------------------------------------------------------------- #
# fs/stat.c
# --------------------------------------------------------------------------- #
p = os.path.join(ROOT, "fs/stat.c")
s = read(p)

EXTERN_STAT = (
    "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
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
    s = insert_block_before_line(s, "SYSCALL_DEFINE4(newfstatat,", EXTERN_STAT)
    print("[patch] fs/stat.c: extern 声明已插入")

if "ksu_handle_stat(&dfd" not in s:
    i = idx(s, "SYSCALL_DEFINE4(newfstatat,")
    s = insert_block_before_line(
        s,
        "error = vfs_fstatat(dfd, filename, &stat, flag)",
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n\tksu_handle_stat(&dfd, &filename, &flag);\n#endif\n",
        i,
    )
    print("[patch] fs/stat.c: newfstatat -> ksu_handle_stat")

if "ksu_handle_newfstat_ret(&fd" not in s:
    i = idx(s, "SYSCALL_DEFINE2(newfstat,")
    s = insert_block_before_line(
        s,
        "return error;",
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n\tksu_handle_newfstat_ret(&fd, &statbuf);\n#endif\n",
        i,
    )
    print("[patch] fs/stat.c: newfstat -> ksu_handle_newfstat_ret")

write(p, s)

# --------------------------------------------------------------------------- #
# fs/exec.c
# 注意：LineageOS 已 backport 新结构，真正逻辑在 __do_execve_file 里
# （do_execveat_common 只是薄包装）。retval / out_ret 都在 __do_execve_file。
# --------------------------------------------------------------------------- #
p = os.path.join(ROOT, "fs/exec.c")
s = read(p)

EXTERN_EXEC = (
    "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
    "__attribute__((hot))\n"
    "extern int ksu_handle_execveat(int *fd, struct filename **filename_ptr,\n"
    "\t\t\t\tvoid *argv, void *envp, int *flags);\n"
    "__attribute__((hot))\n"
    "extern int ksu_handle_post_execveat(int *fd, struct filename **filename_ptr,\n"
    "\t\t\t\tvoid *argv, void *envp, int *flags, int *retval);\n"
    "#endif\n\n"
)

EXEC_HDR = "static int __do_execve_file("

if "ksu_handle_execveat" not in s:
    s = insert_block_before_line(s, EXEC_HDR, EXTERN_EXEC)
    print("[patch] fs/exec.c: extern 声明已插入")

if "ksu_handle_execveat(&fd" not in s:
    i = idx(s, EXEC_HDR)
    if s.find("if (IS_ERR(filename))", i) >= 0:
        s = insert_block_before_line(
            s,
            "if (IS_ERR(filename))",
            "#ifdef CONFIG_KSU_MANUAL_HOOK\n\tksu_handle_execveat(&fd, &filename, &argv, &envp, &flags);\n#endif\n",
            i,
        )
    else:
        s = insert_block_after_line(
            s,
            "int retval;",
            "\n#ifdef CONFIG_KSU_MANUAL_HOOK\n\tksu_handle_execveat(&fd, &filename, &argv, &envp, &flags);\n#endif\n",
            i,
        )
    print("[patch] fs/exec.c: __do_execve_file -> ksu_handle_execveat")

if "ksu_handle_post_execveat(&fd" not in s:
    i = idx(s, EXEC_HDR)
    # out_ret: 是行首标签；用 "out_ret:\n" 精确定位，避开 goto out_ret;
    j = idx(s, "out_ret:\n", i) + len("out_ret:\n")
    s = s[:j] + "#ifdef CONFIG_KSU_MANUAL_HOOK\n\tksu_handle_post_execveat(&fd, &filename, &argv, &envp, &flags, &retval);\n#endif\n" + s[j:]
    print("[patch] fs/exec.c: out_ret -> ksu_handle_post_execveat")

write(p, s)

# --------------------------------------------------------------------------- #
# fs/open.c
# --------------------------------------------------------------------------- #
p = os.path.join(ROOT, "fs/open.c")
s = read(p)

EXTERN_FACCESSAT = (
    "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
    "__attribute__((hot))\n"
    "extern int ksu_handle_faccessat(int *dfd, const char __user **filename_user,\n"
    "\t\t\t\tint *mode, int *flags);\n"
    "#endif\n\n"
)

if "ksu_handle_faccessat" not in s:
    s = insert_block_before_line(s, "SYSCALL_DEFINE3(faccessat,", EXTERN_FACCESSAT)
    print("[patch] fs/open.c: extern 声明已插入")

if "ksu_handle_faccessat(&dfd" not in s:
    i = idx(s, "SYSCALL_DEFINE3(faccessat,")
    # 本版本 SYSCALL_DEFINE3(faccessat) 只有一行 return do_faccessat(...)，在它之前插入
    s = insert_block_before_line(
        s,
        "return do_faccessat(dfd, filename, mode);",
        "#ifdef CONFIG_KSU_MANUAL_HOOK\n\tksu_handle_faccessat(&dfd, &filename, &mode, NULL);\n#endif\n",
        i,
    )
    print("[patch] fs/open.c: faccessat -> ksu_handle_faccessat")

write(p, s)

# --------------------------------------------------------------------------- #
# kernel/reboot.c
# --------------------------------------------------------------------------- #
p = os.path.join(ROOT, "kernel/reboot.c")
s = read(p)

EXTERN_REBOOT = (
    "#ifdef CONFIG_KSU_MANUAL_HOOK\n"
    "extern int ksu_handle_sys_reboot(int magic1, int magic2, unsigned int cmd, void __user **arg);\n"
    "#endif\n\n"
)

if "ksu_handle_sys_reboot" not in s:
    s = insert_block_before_line(s, "SYSCALL_DEFINE4(reboot,", EXTERN_REBOOT)
    print("[patch] kernel/reboot.c: extern 声明已插入")

if "ksu_handle_sys_reboot(magic1" not in s:
    i = idx(s, "SYSCALL_DEFINE4(reboot,")
    anchor = None
    for a in ("int ret = 0;", "int ret;"):
        if s.find(a, i) >= 0:
            anchor = a
            break
    if anchor is None:
        raise SystemExit("[patch] kernel/reboot.c: 找不到 reboot 内插入点")
    s = insert_block_after_line(
        s,
        anchor,
        "\n#ifdef CONFIG_KSU_MANUAL_HOOK\n\tksu_handle_sys_reboot(magic1, magic2, cmd, &arg);\n#endif\n",
        i,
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

print("[patch] 全部 manual hook 检查符号已就位 OK")
