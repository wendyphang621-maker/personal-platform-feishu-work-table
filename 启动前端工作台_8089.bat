@echo off
chcp 65001 >nul
title 行业资讯工作台 - 前端静态服务 (端口 8089)
echo.
echo ================================================
echo   行业资讯工作台 - 前端独立服务
echo   端口: 8089 (与爬虫 8088 完全隔离)
echo ================================================
echo.
echo   推荐方式: 直接双击 index.html (file:// 协议)
echo   本脚本适用: 内网多人访问 / 移动端测试
echo.
echo   启动后请在浏览器访问:
echo   http://localhost:8089/index.html
echo.
echo   按 Ctrl+C 停止服务
echo ================================================
echo.

cd /d "%~dp0"
python -m http.server 8089

pause