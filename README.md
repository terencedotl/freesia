# Freesia

[简体中文](README_zh.md)

## Installation

Use a Linux server you administer. You need Git and sudo access. The installer changes system services and firewall rules. Keep a recovery console available.

### 1. Download Freesia

```bash
git clone https://github.com/terencedotl/freesia.git
cd freesia
```

### 2. Review the settings

```bash
cp -n server/config/setup.conf.example server/config/setup.conf
chmod 600 server/config/setup.conf
vi server/config/setup.conf
```

### 3. Run the installer

Check the operating system with `cat /etc/os-release`. Run only the command for your system.

| System | Command |
| --- | --- |
| Ubuntu or Debian-based systems | `sudo bash server/install-ubuntu.sh` |
| CentOS, RHEL, Rocky Linux, AlmaLinux or Fedora | `sudo bash server/install-centos.sh` |

Follow the prompts. Keep the configuration file and the final output private.
