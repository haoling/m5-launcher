#!/bin/sh
# Name: M5 ランチャーを入れる
# Author: M5 Launcher
# DontUseFBInk
# 脱獄した Kindle の documents/ に USB で置くと本棚に並び、触ると M5 ランチャーを入れる（jobman・SSH は要らない）。
# 入れ終わると本棚に「M5 ランチャー」が置かれるので、これは消してよい。改行は LF のままにする。
curl -fsSL -o /tmp/install.sh https://haoling.github.io/m5-launcher/kindle/install.sh && sh /tmp/install.sh
