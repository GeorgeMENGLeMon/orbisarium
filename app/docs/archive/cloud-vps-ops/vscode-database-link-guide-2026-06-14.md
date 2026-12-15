# VS Code PostgreSQL 远程隧道接入与 SQLTools/Database Projects 配置说明

## 范围与约束

- 目标：本地通过 SSH 隧道连接 Azure VPS 的 PostgreSQL 和 WebUI
- 本地映射端口：
  - PostgreSQL: `15432 -> VPS 127.0.0.1:5432`
  - WebUI: `8765 -> VPS 127.0.0.1:8765`
- 禁止公开暴露数据库与 WebUI 端口
- 不在仓库文件内写入任何数据库密码

## 涉及文件

- `/Users/mengqingliu/Project/GetInformation/getinformation-codex/.vscode/settings.json`
- `/Users/mengqingliu/Project/GetInformation/getinformation-codex/.vscode/extensions.json`
- `/Users/mengqingliu/Project/GetInformation/getinformation-codex/.vscode/getinformation-psql-tunnel.sh`
- `/Users/mengqingliu/Project/GetInformation/getinformation-codex/docs/operations/vscode-database-link-guide-2026-06-14.md`

## AZ CLI 当前快检

- azure-cli 版本：`2.87.0`
- 当前账户环境：`Azure for Students`
- 当前订阅：`95d9f9e1-9c15-45f7-81b5-0abc44824946`（AzureCloud）
- 当前租户：`7f17ed91-9b3c-4ddf-a070-797c7be50a53`
- 当前资源组（已见到）：`rg-getinformation-prod`、`rg-getinformation-student-prod` 等
- 资源提供者状态（当前订阅）：
  - `Microsoft.Sql`: `NotRegistered`
  - `Microsoft.DBforPostgreSQL`: `NotRegistered`

```bash
az provider show --namespace Microsoft.Sql --query "{namespace:namespace,registrationState:registrationState}"
az provider show --namespace Microsoft.DBforPostgreSQL --query "{namespace:namespace,registrationState:registrationState}"

# 如需在该订阅查询/创建 Azure SQL 或 PostgreSQL 资源，可先注册
az provider register --namespace Microsoft.Sql
az provider register --namespace Microsoft.DBforPostgreSQL
```

## 本地配置

### 1) .vscode/extensions.json

```json
{
  "recommendations": [
    "mtxr.sqltools",
    "mtxr.sqltools-driver-pg",
    "ms-mssql.mssql",
    "ms-mssql.sql-database-projects-vscode",
    "ms-mssql.sqlops"
  ]
}
```

说明：

```text
mtxr.sqltools
  SQL 客户端主扩展，负责连接管理和查询执行

mtxr.sqltools-driver-pg
  PostgreSQL Driver，用于 SQLTools 连接 Postgres

ms-mssql.sql-database-projects-vscode
  Database Projects 扩展（按项目管理数据库对象与脚本）
```

### 2) .vscode/settings.json

```json
{
  "sqltools.connections": [
    {
      "name": "getinformation-postgres-ssh-tunnel",
      "driver": "PostgreSQL",
      "server": "127.0.0.1",
      "port": 15432,
      "database": "getinformation",
      "username": "getinfo_admin",
      "askForPassword": true,
      "group": "GetInformation",
      "connectionTimeout": 30,
      "previewLimit": 200,
      "askForSsl": false
    }
  ],
  "sqltools.useNodeRuntime": true,
  "sqltools.results.location": "current",
  "sqltools.useLanguageClient": false,
  "sqltools.messages.timeOut": 60,
  "sqltools.autoDisconnectOnClose": true,
  "sqltools.connectionGroups": [
    "GetInformation"
  ],
  "databaseProjects.folder": ".vscode/database-projects",
  "databaseProjects.showSchemaBrowser": true,
  "databaseProjects.autoSaveOnChange": true,
  "mssql.connections": [
    {
      "name": "getinformation-azure-sql",
      "server": "<your-azure-sql-server>.database.windows.net",
      "database": "getinformation",
      "authenticationType": "SqlLogin",
      "user": "<sql-user>@<your-azure-sql-server>",
      "password": "",
      "encrypt": true,
      "trustServerCertificate": false,
      "connectTimeout": 30,
      "connectionTimeout": 30,
      "commandTimeout": 30
    }
  ],
  "mssql.intelliSense.enableIntelliSense": false,
  "mssql.intelliSense.enableErrorChecking": false,
  "[sql]": {
    "editor.suggestOnTriggerCharacters": false,
    "editor.quickSuggestions": {
      "other": "off",
      "comments": "off",
      "strings": "off"
    },
    "editor.wordBasedSuggestions": "off"
  }
}
```

说明：

```text
- server/port 采用本地隧道地址和 15432，不是 VPS 直连地址
- askForPassword=true 确保不把密码写进文件
- databaseProjects.folder 定位 Database Projects 项目目录
- mssql.intelliSense.enableIntelliSense=false：默认关闭 MSSQL/T-SQL IntelliSense 与联想补全
- sql 语言通用禁用快速建议：适合只想看纯 SQL 文本、不想被补全打断的场景
- mssql.connections 已提供 Azure SQL 连接模板，替换占位符（服务器名、用户名、数据库）即可连上
```

### 3) 可选数据库项目目录

```bash
mkdir -p .vscode/database-projects
```

## SSH 隧道脚本

脚本：`.vscode/getinformation-psql-tunnel.sh`

默认行为：

```text
- 主机别名优先：getinfo-vps
- 如果 ~/.ssh/config 中没有该别名：回退到别名 info
- 如果也没有 info：回退到 azureuser@20.205.235.189
- 映射：15432 -> VPS 127.0.0.1:5432；8765 -> VPS 127.0.0.1:8765
```

### 命令

```bash
cd /Users/mengqingliu/Project/GetInformation/getinformation-codex

# 启动隧道（默认 15432/5432 + 8765）
./.vscode/getinformation-psql-tunnel.sh start

# 查看状态
./.vscode/getinformation-psql-tunnel.sh status

# 停止
./.vscode/getinformation-psql-tunnel.sh stop

# 重启
./.vscode/getinformation-psql-tunnel.sh restart

# 覆盖目标/端口映射
./.vscode/getinformation-psql-tunnel.sh start info 15432 5432 8765
```

## 验证命令（请按顺序执行）

### A. 本机端口是否可用

```bash
lsof -nP -iTCP:15432 -sTCP:LISTEN
lsof -nP -iTCP:8765 -sTCP:LISTEN
```

### B. SSH 隧道是否启动成功

```bash
./.vscode/getinformation-psql-tunnel.sh status
```

### C. psql 连接通道（密码通过交互或环境变量，不写入命令串）

```bash
PGPASSWORD="$YOUR_DB_PASSWORD" psql "postgresql://getinfo_admin@127.0.0.1:15432/getinformation" -c "select now();"
```

### D. 列出表和 schema（连接成功后）

```bash
PGPASSWORD="$YOUR_DB_PASSWORD" psql "postgresql://getinfo_admin@127.0.0.1:15432/getinformation" -c "\dt"
PGPASSWORD="$YOUR_DB_PASSWORD" psql "postgresql://getinfo_admin@127.0.0.1:15432/getinformation" -c "\dn"
```

### E. SQLTools 连接可用性（VS Code）

```text
1. 打开 SQLTools 面板
2. 连接名：getinformation-postgres-ssh-tunnel
3. 选择连接并允许输入密码
4. 运行：select version();
```

## 故障排查

### 0) Azure SQL 插件连接前置

```bash
az provider show --namespace Microsoft.Sql --query "{namespace:namespace,registrationState:registrationState}"
az provider register --namespace Microsoft.Sql
# 再等待几分钟后重试：
az provider show --namespace Microsoft.Sql --query "{namespace:namespace,registrationState:registrationState}"

# 查询 Azure SQL 服务器
az resource list \
  --resource-type "Microsoft.Sql/servers" \
  --query "[].{name:name,resourceGroup:resourceGroup,location:location}" \
  --output table
```

如果 `az resource list` 依然查不到资源，先确认你是否在正确订阅/资源组，或账号是否有对应资源读权限。

### 1) `getinfo-vps` 别名不存在

```text
症状：./getinformation-psql-tunnel.sh 无法启动或 ssh 配置检查不通过
处理：
- 按照你的说明，默认回退顺序是
  1) getinfo-vps
  2) info
  3) azureuser@20.205.235.189
- 当前 .ssh/config 可用别名：info
```

### 1.1) SSH 能启动但本地端口始终不监听

```text
现象：./getinformation-psql-tunnel.sh start 显示已启动，但 lsof/netstat 看不到 127.0.0.1:15432 监听，连接会出现
`connection refused`。
处理：
- 直接看 SSH 连接输出
  ssh -F ~/.ssh/config -v info 'echo hi'
- 检查该账号是否能正常建立 TCP 22 会话
  ssh -F ~/.ssh/config -T -p 22 info
- 在 Azure 云端确认 NSG / 防火墙放行了 SSH（22）并允许该 VPS/本机 IP
- 确认 VPS 上 PostgreSQL 进程已监听本地环回：
  ss -ltnp | grep 5432
```

### 2) `psql` 返回身份认证失败

```text
原因：用户名/密码不正确，或数据库无访问权限
处理：
- 使用 psql 连接测试命令确认用户密码
- 不要在仓库中写死密码
- 可在 VS Code 连接里通过 askForPassword 输入
```

### 3) 连接成功但 `\dt` 报空

```text
原因：目标库 `getinformation` 可能无对象，或 DB 指向不正确
处理：
- 先执行 `\l` 确认当前数据库和可见数据库列表
- 检查是否确实在 getinformation 连接而不是默认库
```

### 4) 端口 15432 无监听/无法连上

```text
- 确认隧道脚本状态：./.vscode/getinformation-psql-tunnel.sh status
- 确认 VPS 侧 PostgreSQL 在 5432 监听本地回环
- 若是 managed DB（如 Azure PostgreSQL Flexible Server），请确认隧道目标是托管 DB 的客户端端口与主机设置是否可通过 SSH 跳板机访问
```

### 5) 若 VPS 用的是本地 sqlite runtime（无外部 PostgreSQL）

```text
现象：15432 无法连通，`psql` 不成立
下一步：
- 检查运行配置是否把 runtime 指向 SQLite（例如 GETINFO_DATABASE_URL 为 sqlite）
- 仅当明确存在 PostgreSQL 并对外仅通过 SSH 回环时再使用本流程
```

## 变更记录

- 更新了 `.vscode/settings.json`（Postgres SSH Tunnel 连接、Database Projects 配置）
- 更新了 `.vscode/extensions.json`（SQLTools + PostgreSQL Driver + Database Projects）
- 更新了 `.vscode/getinformation-psql-tunnel.sh`（start/stop/status/restart + 别名回退）
- 同步更新本说明文档，补充精确命令和故障分支
