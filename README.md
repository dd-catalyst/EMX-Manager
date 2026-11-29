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

## 协作

核心代码、合成案例和测试保存在仓库。真实工程的运行配置、PDK、版图、日志、报告及服务器连接信息由使用者私下维护。运行目录内的清单会包含实际命令和路径。

测试入口为 `python -m unittest discover -s tests -v`。模块契约、审查要求及可领取任务见 [贡献说明](CONTRIBUTING.md)。
