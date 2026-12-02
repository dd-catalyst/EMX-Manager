# EMX Manager

EMX Manager 把一次四端口变压器仿真组织成可以复查的运行记录。本地 Python 负责准备任务、调用求解器、提取差分指标和生成报告。EMX 可以运行在另一台只有求解器和 POSIX shell 的机器上。

## 用解析模型检查安装

在仓库根目录使用 Python 3.9 或更新版本创建并激活虚拟环境，然后运行

```sh
python -m pip install -e .
emxm doctor examples/synthetic.json
emxm run examples/synthetic.json
```

最后一条命令打印新建的运行目录。打开其中的 `report.html` 查看各频点，脚本可直接读取 `metrics.json`。仓库示例是两个浮地串联 RL 绕组，电阻分别为 1 Ω 和 2 Ω。1 GHz 的预期值为 Lp = 2 nH、Ls = 4 nH、M = +2 nH、k ≈ 0.707107、Qp = Qs ≈ 12.5664。

## 桌面设计工作台

运行 `emxm gui` 新建叠层方形变压器，或用 `emxm gui examples/synthetic.json` 打开已有 spec。Windows 在安装依赖后可双击仓库根目录的 `EMX-Manager.cmd`。桌面工作台需要带 Tk 的 Python，Linux 桌面通常需要安装与解释器匹配的 Tk 包。

![EMX Manager 桌面工作台中的叠层方形变压器](docs/workbench.png)

- **版图参数**可独立设置初、次级外径和匝数，共用线宽与匝间距，次级可沿 X 轴平移。预览和 GDS 使用同一组中心线；四个端点标为 P1、P2、S1、S2。模板使用两个导体层，内端点位于绕组内部。工程师需按工艺填写 GDS 层号、datatype、texttype，并为实际布线设计引出和过孔。
- **仿真配置**可编辑端口顺序、扫频、工艺路径和顶层 cell。已有自定义命令可通过「编辑完整 spec」调整。「检查」显示解析后的输入和命令，「运行」使用当前草稿，在 spec 同级的 `runs/` 中保留输入快照、生成的 `layout.gds`、日志、指标和报告。未保存草稿以启动目录为基准。
- **远端求解**可在参数化模板中填写 SSH 主机、可选跳板和服务器上的工艺绝对路径。程序把生成的 GDS 送入新的远端私有工作目录，在该目录执行 EMX，把 S 参数送回本地。主机别名、认证和许可证使用用户自己的环境；密码登录时从启动 GUI 的终端输入。
- **参数助手**默认使用本地离线指令。可输入「线宽改为 6 µm，次级匝数设为 2」「扫频从 1 到 20 GHz」「反接次级」「显示参数」。建议会显示修改前后的值，点击「应用建议」后生效。选择「本机 Ollama」并填写已安装的本地模型名称，可用自由表述提问或修改数值。客户端将当前可编辑数值、对话和问题发送到 `127.0.0.1:11434/api/chat`。回复中的编辑经过同一套参数校验。

带 `layout` 的 spec 也可由 `emxm run` 执行。`{layout}` 表示本次运行生成的 GDS。普通 `source` 导入、既有 GDS 和 SSH 脚本配置仍可在工作台中打开。

## 跑自己的版图

在仓库外或根目录的 `private/` 放置项目配置。从三种入口中选一种。

| 输入 | 模板 | 需要填写 |
| --- | --- | --- |
| 已有 Touchstone | `examples/synthetic.json` | 将 `source` 指向自己的四端口文件 |
| 同机运行 EMX | `examples/solver-template.json` | GDS、顶层 cell、工艺描述、端口及扫频参数 |
| 通过 SSH 运行 EMX | `examples/remote-template.json` | SSH 别名、远端原生命令和绝对输入路径；将 `inputs[0]` 指向本地 `examples/remote-emx.sh` |

以 `emxm doctor private/design.json` 检查配置、端口映射、已声明的本地输入及可执行文件。远端程序、许可证和文件可读性由实际运行检查。执行 `emxm run private/design.json --runs runs` 后，每次尝试都有独立目录。配置、输入摘要、命令、退出码和错误阶段记录在目录内；求解器输出保存在 `solver.log`。用 `emxm debug runs/<run_id>` 查看失败原因及末尾 20 行日志。

将 `ports` 按 **[初级正端，初级负端，次级正端，次级负端]** 填写文件中的端口序号，从 1 开始。先核对 EMX 实际端口表，尤其是带中心抽头或多个地参考的版图。当前分析器要求四个单端口、统一的实数参考阻抗和正的递增频率。

远程模板用系统 SSH 读取用户自己的跳板和认证设置，把脚本送入远端 shell。脚本在新的临时目录运行 EMX，通过标准输出送回 Touchstone，通过标准错误送回日志，日志中包含远端工作目录。远端工艺及版图路径由服务器解析，带空格的路径需要按远端 shell 规则引用。根据工程原有的 EMX 命令设定端口、网格及扫频。运行配置可以执行命令，应由工程使用者维护。

## 指标的物理定义

- Lp、Ls 和 M21 分别取差分绕组阻抗 Z11、Z22、Z21 的虚部除以 2πf。计算 Z 的每一列时，另一绕组开路，每个绕组两端的电流大小相同、方向相反。浮地共模电位仅在不影响差分解时允许不定。
- Q 取各自 Zii 的虚部与实部之比。k21 = M21 / √(Lp·Ls)，保留极性符号。自感非正时 k 留空，电阻非正时对应 Q 留空。
- ILdd21 = −20 log10 |Sdd21|，采用原 S 矩阵的归一化差分波，其他模式匹配。每端 50 Ω 对应绕组差分参考 100 Ω。传输为零时用 JSON null 表示无穷插损。
- 扫频报告呈现每个采样点的等效量。谐振附近及以上应结合阻抗曲线解释。

## 差分互连和多端口模型

对传输线、扇出与无源多端口网络，按 Spectre 实际运行网表中 nport 的信号/参考节点对核对端口序号，再选择输入和输出电压的正负方向。例如：

```sh
emxm link network.s13p --ports 3 1 9 5 --ghz 0 16 32 64
```

四个序号的含义依次为输入正、输入负、输出正、输出负。输出为 JSON，包含差模传输 Sdd21、输入反射 Sdd11、差模输入到输出共模的 Scd21（均以 dB 表示）及 Sdd21 相位。零幅度的 dB 和零幅度信号的相位以 null 表示。测量假设其余端口和模式匹配。实际偏置、开关和负载对整机响应的影响需在电路仿真中求解。

读取器逐频点扫描带完整选项行的 Touchstone 1.x 单端全矩阵 S 参数，支持共同实数参考阻抗及 RI、MA、DB 格式。可选择 DC 和文件中已有频点。为在只有系统 Python 的计算节点运行，可直接调用 `python emxm/link.py network.s13p --ports 3 1 9 5 --ghz 32`。大型模型只需在求解节点保留一份。

## 运行前后检查

### 复查一次 ADE 运行

在生成网表的机器上运行以下命令，将输出保存在工程私有目录：

```sh
emxm inventory /path/to/run/netlist/input.scs > inventory.json
```

清单记录网表和当前可读模型的 SHA-256、实例所在的 subckt 和行号、每个 nport 的信号/参考节点对，以及集总电感参数。模型时间晚于网表时会打标。要复现旧运行，应在运行当时保存这份指纹。检查器识别生成网表中的显式 `nport file="..."` 和 `inductor` 实例，跟随相邻的 `include "netlist"`。其他 include 记录为引用。清单按子电路定义列项，实例次数与运行时层级展开有关。相对模型路径默认以定义所在网表目录为基准，可用 `--model-base` 指定仿真工作目录。文件缺失或端口数不符时仍输出诊断 JSON，并返回非零退出码。

### 在 EMX 启动前核对端口

从待仿真的 OA layout 导出 terminal 名称（每行一个）。例如在 Virtuoso 中打开对应版图，在 CIW 执行下面的 SKILL 表达式，将路径换成工程私有目录。

```lisp
let((fp)
  fp = outfile("/path/to/private/terminals.txt")
  foreach(name geGetEditCellView()~>terminals~>name fprintf(fp "%s\n" name))
  close(fp)
)
```

准备一个端口检查配置，例如：

```json
{
  "gds": "device.gds",
  "oa_terminals": "terminals.txt",
  "emx_script": "runemx.sh",
  "expected": ["PRIMARY_P", "PRIMARY_N", "SECONDARY_P", "SECONDARY_N"]
}
```

`expected` 使用目标模型的信号标签及顺序。可选字段 `form` 指向包含 `"Signals" "..."` 的 EMX 表单文本。从配置文件所在目录解析输入路径。执行 `emxm ports ports.json` 会核对脚本中显式的 `-p alias=label` 和 `-i alias`、OA terminal 以及 GDS TEXT。GDS 检查从求解顶层 cell 开始，按 `-l` 指定的深度跟踪 SREF/AREF，未指定深度时只检查顶层。成功表示名称可见且顺序一致；金属层映射、pin 位置和电气连通性仍需结合 EMX 检查。

原生 EMX 运行配置中加入 `"port_check": "ports.json"`，即可在 `doctor` 和 `run` 中执行同一检查。此时检查器直接使用即将执行的 argv，GDS 参数使用绝对路径或 `{input0}`。远程工程可在计算节点运行 `python ports.py ports.json`，并仅在退出码为 0 时启动原生命令。两个独立检查器 `emxm/ports.py`、`emxm/inventory.py` 只依赖 Python 标准库。

## 许可证与贡献

核心代码、合成案例和测试保存在仓库。真实工程的运行配置、PDK、版图、日志、报告及服务器连接信息由使用者私下维护。运行目录内的清单会包含实际命令和路径。

EMX Manager 的代码按 [MIT License](LICENSE) 发布。运行原生求解需要自行配置 EMX 及相应的许可证。

测试入口为 `python -m unittest discover -s tests -v`。模块契约、审查要求及可领取任务见 [贡献说明](CONTRIBUTING.md)。
