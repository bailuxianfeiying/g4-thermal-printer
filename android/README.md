# 喵喵机 app 接入咕咕机 G4（Android 侧）

> 把喵喵机 App 的打印链路换成咕咕机的 GTx 协议，让喵喵机 App 能直接驱动咕咕机 G4 热敏打印机。

**这个仓库不含任何 APK。** 原理是反编译你手上的正版 App、注入少量 smali、重新打包签名，
因此你需要自备原版 APK。详见下方[法律与使用边界](#法律与使用边界)。

技术改造的来龙去脉、每一处注入的源码依据、以及踩过的坑，都在
[`docs/G4接入说明.md`](docs/G4接入说明.md)。协议与抓包分析在
[`docs/抓包与协议分析.md`](docs/抓包与协议分析.md)。

---

## 为什么需要这样一个补丁

咕咕机 App 的部分服务端功能已经下线，但**打印机本身完全正常**。喵喵机 App 的功能更完整，
两者的打印通道又是同一套底层——经典蓝牙 SPP（UUID `00001101-0000-1000-8000-00805F9B34FB`）。

所以思路是：**不换连接方式，只换协议层**。喵喵机 App 连上 G4 之后，
把它发往打印机的字节流截下来，改由我们自己的桥接类按 GTx 协议重新编码发送。

## 目录结构

```
android/
├── bridge/                     桥接类源码（新增包 com.paperang.gtxbridge）
│   └── com/paperang/gtxbridge/
│       ├── G4Proto.java        GTx 帧构造（0xAA 帧头、TLV、校验）
│       ├── G4Bitmap.java       Bitmap → 1bpp BMP（含抖动、膨胀、双边阈值）
│       └── G4Bridge.java       与喵喵机 App 的粘合层（反射调用，不依赖其类）
├── patches/                    注入脚本（幂等，锚点不唯一就报错退出）
│   ├── patch_smali.py          classes7.dex：协议与打印路径，8 组 9 个点
│   ├── patch_smali1.py         classes.dex：绕过签名完整性检测，2 处
│   ├── patch_smali3.py         classes3.dex：跳过服务端设备登录，1 处
│   ├── patch_smali3b.py        classes3.dex：设备信息页 + 去更新，2 处
│   └── patch_smali3c.py        classes3.dex：截图宽度不钳制，1 处
├── build/
│   ├── build.sh                一键构建（0-9 共 10 步）
│   ├── extract_dex.py          从原 APK 抽出三个要改的 dex
│   └── repack.py               按原包的压缩方式替换 dex，剥掉旧签名
├── verify/                     校验脚本（改完必须跑）
├── analysis/                   抓包解析脚本，见下「抓包脚本」
├── preview/                    二值化策略的离线对比（不进构建流程）
└── docs/                       技术说明与协议分析
```

## 准备工具链

这个方案不需要 Android Studio，也不需要 gradle。需要的只有几个命令行 jar：

| 用途 | 需要的文件 | 说明 |
| --- | --- | --- |
| 编译桥接类 | `javac`（JDK 8+） | 用 `-source 8 -target 8` |
| 编译桥接类 | `android.jar` | 任意 API 33/34 platform 即可，只用 `-bootclasspath` |
| 转 dex | `d8.jar` | 在 Android build-tools 的 `lib/` 下 |
| 反编译 / 汇编 | `baksmali-2.5.2.jar`、`smali-2.5.2.jar` | github.com/JesusFreke/smali |
| 对齐 | `zipalign` | build-tools |
| 签名 | `apksigner.jar` 或 `apksigner` | build-tools 的 `lib/` 下 |
| 原版 APK | 喵喵机 App | 自己准备，见下 |

默认目录约定（都可用环境变量覆盖）：

```
<工作根>/                      G4_DEV_ROOT
├── cn.paperang.mm.apk         原始 APK（必需）
├── cn.paperang.mm_g4.apk      输出（G4_OUT_APK）
├── tools/                     smali / baksmali 的 jar
├── sdkroot/android-UpsideDownCake/android.jar
└── sdkdl/bt/android-14/       build-tools：zipalign.exe、lib/{d8,apksigner}.jar
```

## 构建

```bash
# 最简：工作根就是仓库根，中间产物落在 android/work/
bash android/build/build.sh

# 或者显式指定
G4_DEV_ROOT=/path/to/work \
G4_WORK=/path/to/work/android-work \
G4_SRC_APK=/path/to/cn.paperang.mm.apk \
G4_OUT_APK=/path/to/out.apk \
bash android/build/build.sh
```

脚本会依次做：

```
0. 准备 smali 原始副本   从原 APK 抽出 classes.dex / classes3.dex / classes7.dex 并 baksmali
                         （只做一次，之后复用 smali1_orig / smali3_orig / smali7_orig）
1. javac                 编译桥接类
2. d8                    转成 dex
3. baksmali              转成 smali
4. classes7.dex          拷桥接 smali + 注入 8 组（协议与打印路径）
5. classes3.dex          注入 4 处（设备登录、设备信息页、去更新、截图宽度）
6. classes.dex           注入 2 处（签名完整性检测）
7. repack                按原包压缩方式替换三个 dex，剥掉旧签名
8. zipalign              必须在 apksigner 之前
9. apksigner             签名（密钥不存在则自动生成）
```

任何一步失败立刻退出。第 0 步只解三个 dex，其余 7 个原样保留。

**已验证**：在一个空的 `G4_WORK` 目录下从头跑通全流程，产物 170,033,653 字节，
与手工逐步构建的结果一致；`apksigner verify` v1/v2/v3 全绿。

签名密钥（`android/work/g4debug.jks`）不存在时脚本会自动用 `keytool` 生成，
口令默认 `android`，可用 `G4_KS_PASS` 覆盖。

## 校验

```bash
python android/verify/check_apk.py       # APK 结构、dex 尺寸、arsc 压缩方式
python android/verify/dump_all.py        # 把三个 dex 反汇编成文本（dexdump 读不了中文路径）
python android/verify/check_final2.py    # 逐项断言注入是否到位（22 项）
python android/verify/verify_copy.py     # 分页截图是否做了深拷贝
python android/verify/verify_cutoff.py   # 双边阈值常量是否进了 dex
```

`check_final2.py` 会断言：签名校验的两处绕过、8 组协议注入、3 处设备侧注入、
`com.paperang.gtxbridge` 的 11 个类都在 `classes7.dex` 里。

## 抓包脚本

`analysis/` 下的脚本用来解析官方 App 打印时的 HCI 抓包——协议事实都是这样得出的。
抓包文件（`.cfa`，btsnoop 格式）放进 `android/work/capture*/`，或直接作为参数传入。

```bash
export G4_WORK=/path/to/work                  # 默认 android/work

python android/analysis/parse_frames3.py 抓包.cfa    # 总览：分帧结果
python android/analysis/ordered_frames.py 抓包.cfa   # 双向按时序排列，带 TLV 摘要
python android/analysis/g4_cmds2.py                  # 列出所有非打印帧
python android/analysis/pkt_len.py 抓包.cfa          # 逐包长度、BMP 头
python android/analysis/stream_timing.py 抓包.cfa    # 每帧发送时刻与间隔（流控实测）
python android/analysis/g4_bmp3.py                   # 按组重组 payload 并校验 BMP 头
python android/analysis/cmp_payload.py 抓包.cfa      # 比对同一文件里两次打印的数据
```

不带参数时，`g4_cmds2.py` / `g4_bmp3.py` 会自动扫 `work/capture*/` 下的全部 `.cfa`。

`g4_cmds2.py` 是「协议里没有纸张类型命令」这个结论的直接来源：遍历多份抓包，
非打印帧只有 `cmd=0x01`（设备信息）和 `cmd=0x03`（打印前导），没有任何设置帧。

`parse_frames3.py` 是共用基础库（btsnoop → HCI ACL 分片重组 → L2CAP → RFCOMM → `0xAA` 帧）。
自己写新脚本时注意它三个反直觉的返回值：`rfcomm_streams()` 返回 `(streams, dlci_of)` 元组；
`scan_frames()` 返回 `(off, cmd, payload, raw)` 四元组，`payload` 已去掉帧头帧尾与校验；
流字典的键是 `('HOST', 0x40, 2)` 这种三元组。

## 调试

**`adb logcat` 抓不到这个 App 的任何 Java 日志**——它不是 debuggable 构建，
系统层会直接屏蔽。真正有用的日志在 App 自己写的文件里：

```bash
adb pull /sdcard/Android/data/cn.paperang.mm/files/.miaomiao/.paperang_log/paperang_note.txt
```

桥接类的日志走 `android.util.Log`，tag 是 `GtxBridge`，也会进这个文件。
具体该找哪些关键字，见 [`docs/G4接入说明.md` 第 6 节](docs/G4接入说明.md)。

## 注入点总览（15 处）

| dex | 位置 | 作用 |
| --- | --- | --- |
| `classes7` | `BluetoothManager.sendPartitiveImage` | 截屏打印的真实路径，接管为拼长图后按 GTx 发送 |
| `classes7` | `BluetoothManager.sendImage`（4 参 / 3 参） | 单图打印入口 |
| `classes7` | `BluetoothManager.sendRawData` | 裸位图入口 |
| `classes7` | `DataAnalyzeUtil.compositeDataBytes` | 把 GTx 回包（`0xAA`）从喵喵机协议栈里摘出来 |
| `classes7` | `BluetoothManager.onDeviceFound` | 设备名白名单放行 `MEMOBIRD` / `G4` |
| `classes7` | `BluetoothManager$1.handleMessage` case 54 | 连上后不做喵喵机协议初始化，改用 G4 的 |
| `classes7` | `BluetoothManager.sendData`（2 个重载） | 丢弃喵喵机自有 0207 帧，避免污染串口 |
| `classes3` | `BluetoothDeviceConnectHelper.checkIfValid` | 跳过服务端设备登录（G4 的 SN 不在喵喵机库里） |
| `classes3` | `DeviceManageActivity.getBatteryLevel` | 电量与自动关机时间改走 GTx 握手帧 |
| `classes3` | `MainTabLayerPresenter.checkUpgrade` | 关掉自动更新检查 |
| `classes3` | `ViewPageCaptureHelper.startPrepare` | 允许 `scale < 1`，让截图按 576 原生渲染 |
| `classes` | `AppSignatureVerifier.shouldVerify` / `matchesTrustedDigest` | 改成自己的签名后跳过完整性检测 |

## 已知限制

- **纸张类型（不干胶 / 普通纸）在蓝牙协议里没有对应命令。** 抓了两次打印的完整字节流
  （一次不干胶、一次普通纸）逐字节相同，只有设备信息帧与打印数据帧，没有任何设置帧。
  要换纸型只能靠设备按键或纸卷本身。论证见 [`docs/抓包与协议分析.md`](docs/抓包与协议分析.md)。
- **灰阶是抖动的，不是真灰阶。** G4 只接受 1bpp，中间调用 Floyd–Steinberg 模拟。
  照片类内容会看出网点。
- 设备型号在 App 里会显示成 `P2`。这是故意的——`P2` 在喵喵机内部映射到 576 点宽，
  正是 G4 需要的宽度；写 `G4` 反而会掉进"未知型号"分支，截图不缩放、最后再压一次，字会糊。
- 只在 vivo V2352GA / Android 16 上验证过。其他机型行为未知。

## 法律与使用边界

这个补丁**修改的是你自己设备上已安装的 App**，用途是让一台你已经拥有的打印机继续工作。
仓库里只放原创代码（桥接类、构建脚本、注入脚本），**不含**：

- 任何 APK（原版或改造版）
- 反编译产物（`smali` 目录、`dex`）
- 签名密钥
- 真实设备 MAC / 序列号
- 蓝牙抓包原始文件

使用前请确认：你拥有该 App 与打印机，改造仅限自用，不再分发改造后的安装包。
原 App 的著作权归其开发者所有。
