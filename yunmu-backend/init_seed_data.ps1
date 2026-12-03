# ============================================================================
# 动物档案种子数据 - 高原牛羊行为AI监测系统
# 用途：数据库重建后初始化 animals 表（个体档案 + 项圈绑定关系）
#
# 背景（为什么这个脚本是必需的）：
#   链路入口 MqttMessageHandler.extractDeviceAndAnimal 会用项圈号反查动物档案
#   （animalRepository.findByDeviceCode），查不到绑定关系时 animalId 为 null，
#   该包数据会被直接丢弃（不调 Python、不写业务表、不推送）。
#   因此 device_code 必须完整配置，否则页面无数据且无任何报错提示。
#
# 约定：
#   1. 本系统不以名字标识动物，个体只用 animal_id 标识（本脚本不写入任何名称）。
#   2. 一个项圈同一时刻只能绑定一只动物（device_code 有唯一约束）。
#   3. 幂等：重复执行会覆盖同号档案。
# ============================================================================

$connStr = "Server=localhost,1433;Database=yunmu_db;User Id=sa;Password=1234567890;TrustServerCertificate=True;"
$conn = New-Object System.Data.SqlClient.SqlConnection($connStr)
$conn.Open()

function Invoke-Sql($sql, $desc) {
    $cmd = $conn.CreateCommand()
    $cmd.CommandText = $sql
    try {
        $cmd.ExecuteNonQuery() | Out-Null
        Write-Output "  [OK]  $desc"
    } catch {
        Write-Output "  [ERR] $desc : $($_.Exception.Message.Split("`n")[0])"
    }
}

$now = (Get-Date).ToString("yyyy-MM-ddTHH:mm:ss")

Write-Output "=== 初始化动物档案 ==="

Invoke-Sql "DELETE FROM animals WHERE animal_id IN ('cow_001','cow_002','sheep_001')" "清理同号旧档案"

# 个体档案：animal_id / 物种 / 绑定项圈号 / 品种 / 年龄 / 体重
$animals = @(
    @{ id = 'cow_001';   type = 'cow';   code = '7249'; breed = '荷斯坦';   age = 4; weight = 520.5 },
    @{ id = 'cow_002';   type = 'cow';   code = '7250'; breed = '西门塔尔'; age = 3; weight = 478.0 },
    @{ id = 'sheep_001'; type = 'sheep'; code = '7251'; breed = '小尾寒羊'; age = 2; weight = 52.3 }
)

foreach ($a in $animals) {
    $sql = "INSERT INTO animals (animal_id,animal_type,device_code,breed,age,weight,pasture_id,owner_id,create_time,update_time) " +
           "VALUES (N'$($a.id)',N'$($a.type)',N'$($a.code)',N'$($a.breed)',$($a.age),$($a.weight),N'pasture_tibet_01',N'herder_01','$now','$now')"
    Invoke-Sql $sql "$($a.id) [$($a.type)] <- 项圈 $($a.code) / $($a.breed)"
}

Write-Output ""
Write-Output "=== 绑定关系校验（device_code 为空表示该项圈上报会被丢弃） ==="
$cmd = $conn.CreateCommand()
$cmd.CommandText = "SELECT animal_id, animal_type, device_code, breed FROM animals ORDER BY animal_id"
$reader = $cmd.ExecuteReader()
$n = 0
while ($reader.Read()) {
    $code = $reader["device_code"]
    $flag = if ([string]::IsNullOrWhiteSpace([string]$code)) { "  <== 未绑定" } else { "" }
    Write-Output ("  {0,-10} {1,-6} 项圈={2,-7} {3}{4}" -f $reader["animal_id"], $reader["animal_type"], $code, $reader["breed"], $flag)
    $n++
}
$reader.Close()
Write-Output "  共 $n 条档案"

$conn.Close()
Write-Output ""
Write-Output "=== 完成 ==="
