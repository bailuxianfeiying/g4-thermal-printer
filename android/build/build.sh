#!/bin/bash
# 一键构建：javac -> d8 -> baksmali -> 注入 -> 汇编 -> repack -> zipalign -> apksigner
#
# 路径约定（都可用同名环境变量覆盖）：
#   G4_DEV_ROOT  工作根，需要里面有 tools/  sdkroot/  sdkdl/ 以及原始 APK
#                默认 = 仓库根（本脚本位于 <仓库根>/android/build/）
#   G4_WORK      中间产物目录，默认 = <仓库根>/android/work
#   G4_SRC_APK   原始喵喵机 APK，默认 = <G4_DEV_ROOT>/cn.paperang.mm.apk
#   G4_OUT_APK   输出的改造版 APK，默认 = <G4_DEV_ROOT>/cn.paperang.mm_g4.apk
#
# 需要准备的目录：
#   tools/        smali-2.5.2.jar  baksmali-2.5.2.jar
#   sdkroot/      android-UpsideDownCake/android.jar
#   sdkdl/bt/     Android build-tools（zipalign.exe、lib/apksigner.jar、lib/d8.jar）
set -e

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"

DEV="${G4_DEV_ROOT:-$REPO}"
WORK="${G4_WORK:-$REPO/android/work}"
SRC_APK="${G4_SRC_APK:-$DEV/cn.paperang.mm.apk}"
OUT_APK="${G4_OUT_APK:-$DEV/cn.paperang.mm_g4.apk}"

PATCH="$HERE/../patches"
SDK="$DEV/sdkroot/android-UpsideDownCake/android.jar"
D8="$DEV/sdkdl/bt/android-14/lib/d8.jar"
BT="$DEV/sdkdl/bt/android-14"
TOOLS="$DEV/tools"

# Java 25 需要显式加进 PATH（按你自己的 JDK 改）
if [ -z "$JAVA_HOME" ] && [ -d "/c/Program Files/Zulu/zulu-25" ]; then
  export PATH="/c/Program Files/Zulu/zulu-25/bin:$PATH"
fi

for f in "$SDK" "$D8" "$BT/zipalign.exe" "$BT/lib/apksigner.jar" \
         "$TOOLS/smali-2.5.2.jar" "$TOOLS/baksmali-2.5.2.jar" "$SRC_APK"; do
  [ -e "$f" ] || { echo "[FAIL] 缺少 $f"; exit 1; }
done

mkdir -p "$WORK"
cd "$WORK"
mkdir -p outdex
echo "DEV_ROOT = $DEV"
echo "WORK     = $WORK"
echo "SRC_APK  = $SRC_APK"

echo "== 0. 准备 smali 原始副本（首次需要，之后复用）=="
# patch 脚本都是「恢复干净副本 -> 注入」的模式，所以需要 smaliX_orig。
# 只解 classes.dex / classes3.dex / classes7.dex 三个，其余 dex 原样保留不碰。
if [ -d smali1_orig ] && [ -d smali3_orig ] && [ -d smali7_orig ]; then
  echo "   已存在，跳过"
else
  python "$HERE/extract_dex.py" "$SRC_APK" apk
  [ -d smali1_orig ] || java -Xmx4g -jar "$TOOLS/baksmali-2.5.2.jar" d apk/classes.dex  -o smali1_orig
  [ -d smali3_orig ] || java -Xmx6g -jar "$TOOLS/baksmali-2.5.2.jar" d apk/classes3.dex -o smali3_orig
  [ -d smali7_orig ] || java -Xmx6g -jar "$TOOLS/baksmali-2.5.2.jar" d apk/classes7.dex -o smali7_orig
  echo "   smali1_orig / smali3_orig / smali7_orig 就绪"
fi

echo "== 1. javac =="
rm -rf bridge/out bridge/dexout bridge/smali
mkdir -p bridge/out
javac -source 8 -target 8 -bootclasspath "$SDK" -encoding UTF-8 -Xlint:-options \
  -d bridge/out \
  "$HERE"/../bridge/com/paperang/gtxbridge/G4Bitmap.java \
  "$HERE"/../bridge/com/paperang/gtxbridge/G4Bridge.java \
  "$HERE"/../bridge/com/paperang/gtxbridge/G4Proto.java
echo "   class 数: $(find bridge/out -name '*.class' | wc -l)"

echo "== 2. d8 =="
mkdir -p bridge/dexout
find bridge/out -name '*.class' > bridge/classes.txt
java -Xmx4g -cp "$D8" com.android.tools.r8.D8 --min-api 21 \
  --output bridge/dexout --lib "$SDK" @"bridge/classes.txt"
echo "   $(stat -c%s bridge/dexout/classes.dex) 字节"

echo "== 3. baksmali =="
java -Xmx4g -jar "$TOOLS/baksmali-2.5.2.jar" d bridge/dexout/classes.dex -o bridge/smali
echo "   smali 数: $(ls bridge/smali/com/paperang/gtxbridge/*.smali | wc -l)"

echo "== 4. classes7.dex =="
rm -rf smali7 && cp -r smali7_orig smali7
mkdir -p smali7/com/paperang/gtxbridge
cp bridge/smali/com/paperang/gtxbridge/*.smali smali7/com/paperang/gtxbridge/
echo "   桥接关键字命中: $(grep -c 'isG4Device\|onRecvIfG4\|onConnectedIfG4\|printPartitive\|filterSend\|onBatteryRequest\|shouldSkipUpgradeCheck\|shouldSkipServerAuth\|allowDownscale' smali7/com/paperang/gtxbridge/G4Bridge.smali)"
python "$PATCH/patch_smali.py"
java -Xmx6g -jar "$TOOLS/smali-2.5.2.jar" a smali7 -o outdex/classes7.dex
echo "   classes7.dex $(stat -c%s outdex/classes7.dex) 字节"

echo "== 5. classes3.dex =="
rm -rf smali3 && cp -r smali3_orig smali3
rm -rf smali3/com/paperang/gtxbridge
python "$PATCH/patch_smali3.py"
python "$PATCH/patch_smali3b.py"
python "$PATCH/patch_smali3c.py"
java -Xmx6g -jar "$TOOLS/smali-2.5.2.jar" a smali3 -o outdex/classes3.dex
echo "   classes3.dex $(stat -c%s outdex/classes3.dex) 字节"

echo "== 6. classes.dex =="
# patch_smali1.py 是就地修改 smali1_orig（幂等，已注入则 SKIP）
python "$PATCH/patch_smali1.py"
java -Xmx6g -jar "$TOOLS/smali-2.5.2.jar" a smali1_orig -o outdex/classes.dex
echo "   classes.dex $(stat -c%s outdex/classes.dex) 字节"

echo "== 7. repack =="
G4_SRC_APK="$SRC_APK" G4_WORK="$WORK" python "$HERE/repack.py"

echo "== 8. zipalign =="
"$BT/zipalign.exe" -p -f 4 mm_g4_unsigned.apk mm_g4_aligned.apk
"$BT/zipalign.exe" -c -v 4 mm_g4_aligned.apk > /dev/null && echo "   ALIGN_OK"

echo "== 9. apksigner =="
# 签名密钥不进仓库，首次构建时自动生成一个本地调试密钥（密码可用环境变量覆盖）
KS="$WORK/g4debug.jks"
KSPASS="${G4_KS_PASS:-android}"
if [ ! -f "$KS" ]; then
  echo "   生成调试签名密钥 $KS"
  keytool -genkeypair -keystore "$KS" -alias g4 -keyalg RSA -keysize 2048 \
    -validity 10000 -storepass "$KSPASS" -keypass "$KSPASS" \
    -dname "CN=G4 Patch, O=Local, C=CN"
fi
java -jar "$BT/lib/apksigner.jar" sign --ks "$KS" --ks-key-alias g4 \
  --ks-pass "pass:$KSPASS" --key-pass "pass:$KSPASS" --min-sdk-version 21 \
  --out "$OUT_APK" mm_g4_aligned.apk
java -jar "$BT/lib/apksigner.jar" verify -v "$OUT_APK" 2>&1 | head -8
echo "== DONE: $(stat -c%s "$OUT_APK") 字节 =="
