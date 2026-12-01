cmake_minimum_required(VERSION 3.28)
project(xiaotu_site LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 23)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
if(MSVC)
    add_compile_options(/utf-8)
endif()

# FENESTRA_ROOT 指向 Fenestra 仓库根目录（CMake 变量或环境变量）。
if(NOT FENESTRA_ROOT)
    set(FENESTRA_ROOT "$ENV{FENESTRA_ROOT}")
endif()
if(NOT FENESTRA_ROOT)
    message(FATAL_ERROR "请设置 FENESTRA_ROOT 指向 Fenestra 仓库")
endif()

add_subdirectory(${FENESTRA_ROOT} fenestra)

set(SITE_ROOT ${CMAKE_CURRENT_SOURCE_DIR}/..)
set(STAGE_DIR ${CMAKE_CURRENT_BINARY_DIR}/site-dist)
set(ASSETS_GEN ${CMAKE_CURRENT_BINARY_DIR}/generated/assets.gen.cpp)

# 参与嵌入的站点文件：只收页面与资源，排除 .git、desktop/ 自身与发布脚本。
file(GLOB_RECURSE SITE_FILES
    ${SITE_ROOT}/index.html
    ${SITE_ROOT}/404.html
    ${SITE_ROOT}/robots.txt
    ${SITE_ROOT}/sitemap.xml
    ${SITE_ROOT}/assets/*
    ${SITE_ROOT}/about/*
    ${SITE_ROOT}/devcard/*
    ${SITE_ROOT}/docs/*
    ${SITE_ROOT}/download/*
    ${SITE_ROOT}/mote/*
    ${SITE_ROOT}/privacy/*
    ${SITE_ROOT}/xiaotu/*)

# 先复制到暂存目录再交给 fns embed：避免把 .git 与构建目录嵌进资源表。
add_custom_command(
    OUTPUT ${ASSETS_GEN}
    COMMAND ${CMAKE_COMMAND} -E rm -rf ${STAGE_DIR}
    COMMAND ${CMAKE_COMMAND} -E make_directory ${STAGE_DIR}
    COMMAND ${CMAKE_COMMAND} -E copy_directory ${SITE_ROOT}/assets ${STAGE_DIR}/assets
    COMMAND ${CMAKE_COMMAND} -E copy_directory ${SITE_ROOT}/about ${STAGE_DIR}/about
    COMMAND ${CMAKE_COMMAND} -E copy_directory ${SITE_ROOT}/devcard ${STAGE_DIR}/devcard
    COMMAND ${CMAKE_COMMAND} -E copy_directory ${SITE_ROOT}/docs ${STAGE_DIR}/docs
    COMMAND ${CMAKE_COMMAND} -E copy_directory ${SITE_ROOT}/download ${STAGE_DIR}/download
    COMMAND ${CMAKE_COMMAND} -E copy_directory ${SITE_ROOT}/mote ${STAGE_DIR}/mote
    COMMAND ${CMAKE_COMMAND} -E copy_directory ${SITE_ROOT}/privacy ${STAGE_DIR}/privacy
    COMMAND ${CMAKE_COMMAND} -E copy_directory ${SITE_ROOT}/xiaotu ${STAGE_DIR}/xiaotu
    COMMAND ${CMAKE_COMMAND} -E copy
        ${SITE_ROOT}/index.html ${SITE_ROOT}/404.html
        ${SITE_ROOT}/robots.txt ${SITE_ROOT}/sitemap.xml ${STAGE_DIR}/
    COMMAND $<TARGET_FILE:fns_cli> embed ${STAGE_DIR} ${ASSETS_GEN}
    DEPENDS ${SITE_FILES} fns_cli
    COMMENT "Embedding xiaotu.online assets with fns embed"
    VERBATIM)

add_executable(xiaotu_site src/main.cpp ${ASSETS_GEN})
set_target_properties(xiaotu_site PROPERTIES OUTPUT_NAME "xiaotu-site")
target_link_libraries(xiaotu_site PRIVATE fns_kernel fns_platform)

# WebView2Loader.dll 是运行时依赖，必须与可执行文件同目录。
if(WIN32)
    add_custom_command(TARGET xiaotu_site POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
            ${FENESTRA_ROOT}/third_party/webview2/bin/x64/WebView2Loader.dll
            $<TARGET_FILE_DIR:xiaotu_site>
        COMMENT "Copying WebView2Loader.dll next to xiaotu-site.exe")
endif()
