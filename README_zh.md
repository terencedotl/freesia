# Freesia

[English](README.md)

## 安装

请在自己管理的 Linux 服务器上操作。需要安装 Git 并具备 sudo 权限。安装程序会修改系统服务和防火墙规则，请确保可以通过控制台恢复访问。

### 1. 下载 Freesia

```bash
git clone https://github.com/terencedotl/freesia.git
cd freesia
```

### 2. 检查设置

```bash
cp -n server/config/setup.conf.example server/config/setup.conf
chmod 600 server/config/setup.conf
vi server/config/setup.conf
```

### 3. 运行安装程序

用 `cat /etc/os-release` 确认操作系统，只执行对应的一条命令。

| 系统 | 命令 |
| --- | --- |
| Ubuntu 或基于 Debian 的系统 | `sudo bash server/install-ubuntu.sh` |
| CentOS、RHEL、Rocky Linux、AlmaLinux 或 Fedora | `sudo bash server/install-centos.sh` |

按提示完成安装。请妥善保管配置文件和安装结束时的输出，不要公开分享。
