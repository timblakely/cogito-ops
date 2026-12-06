#!/bin/bash
set -u
set +e
mkdir -p /artifacts /opt/ffmpeg/share/doc/ffmpeg
echo 1000 > /proc/self/oom_score_adj 2>/dev/null || true
cd /tmp

record() {
  name=$1; shift
  "$@" > "/artifacts/$name.log" 2>&1
  printf '%s\n' "$?" > "/artifacts/$name.exit"
}

ffmpeg_fetch() {
  curl -fsSL "https://ffmpeg.org/releases/ffmpeg-${FFMPEG_VERSION}.tar.xz" -o ffmpeg.tar.xz
}
ffmpeg_checksum() {
  echo "${FFMPEG_SHA256}  ffmpeg.tar.xz" | sha256sum -c -
}
ffmpeg_extract() {
  tar -xJf ffmpeg.tar.xz && cd "ffmpeg-${FFMPEG_VERSION}"
}
ffmpeg_configure() {
  cd "/tmp/ffmpeg-${FFMPEG_VERSION}" && ./configure --prefix=/opt/ffmpeg --enable-shared --disable-static --disable-debug \
    --disable-programs --disable-doc --disable-network --disable-autodetect --disable-everything \
    --disable-avdevice --disable-avfilter --enable-swresample \
    --enable-zlib --enable-libdav1d --enable-libwebp \
    --enable-demuxer=mov,matroska,avi,mpegts,flv,ogg,gif,apng,image2pipe,image_png_pipe,image_jpeg_pipe,image_jpegls_pipe,image_jpegxl_pipe,image_webp_pipe,image_bmp_pipe,image_tiff_pipe,image_qoi_pipe,image_pgm_pipe,image_ppm_pipe,image_pbm_pipe,image_pam_pipe,image_gif_pipe,wav,w64,mp3,flac,aac,aiff \
    --enable-decoder=h264,hevc,vp8,vp9,libdav1d,mpeg4,mpeg1video,mpeg2video,mjpeg,jpegls,png,apng,gif,webp,bmp,tiff,qoi,pgm,ppm,pbm,pam,pgmyuv,theora,vp3,flv,h263,pcm_u8,pcm_s16le,pcm_s16be,pcm_s24le,pcm_s24be,pcm_s32le,pcm_s32be,pcm_f32le,pcm_f32be,pcm_f64le,pcm_alaw,pcm_mulaw,mp3float,mp2float,flac,vorbis,opus,aac \
    --enable-encoder=png,mjpeg,libwebp,libopenh264,aac --enable-muxer=mp4 --enable-libopenh264 \
    --enable-parser=h264,hevc,vp8,vp9,av1,mpeg4video,mpegvideo,mjpeg,png,gif,bmp,webp,vp3,qoi,pnm,h263,jpegxl,mpegaudio,flac,aac,vorbis,opus
}
ffmpeg_make() { make -C "/tmp/ffmpeg-${FFMPEG_VERSION}" -j"${JOBS}"; }
ffmpeg_install() { make -C "/tmp/ffmpeg-${FFMPEG_VERSION}" install; }
ffmpeg_docs() {
  mkdir -p /opt/ffmpeg/share/doc/ffmpeg
  cp "/tmp/ffmpeg-${FFMPEG_VERSION}/LICENSE.md" "/tmp/ffmpeg-${FFMPEG_VERSION}/COPYING.LGPLv2.1" /opt/ffmpeg/share/doc/ffmpeg/
  sed -n 's/^#define FFMPEG_CONFIGURATION "\(.*\)"$/\1/p' "/tmp/ffmpeg-${FFMPEG_VERSION}/config.h" > /opt/ffmpeg/share/doc/ffmpeg/CONFIGURATION
  echo "https://ffmpeg.org/releases/ffmpeg-${FFMPEG_VERSION}.tar.xz, sha256 ${FFMPEG_SHA256}" > /opt/ffmpeg/share/doc/ffmpeg/SOURCE
}

record ffmpeg-fetch ffmpeg_fetch
if [ "$(cat /artifacts/ffmpeg-fetch.exit)" = 0 ]; then
  record ffmpeg-checksum ffmpeg_checksum
  if [ "$(cat /artifacts/ffmpeg-checksum.exit)" = 0 ]; then
    record ffmpeg-extract ffmpeg_extract
    record ffmpeg-configure ffmpeg_configure
    if [ "$(cat /artifacts/ffmpeg-configure.exit)" = 0 ]; then
      record ffmpeg-make ffmpeg_make
      if [ "$(cat /artifacts/ffmpeg-make.exit)" = 0 ]; then
        record ffmpeg-install ffmpeg_install
        record ffmpeg-docs ffmpeg_docs
      fi
    fi
  fi
fi
exit 0
