-- ============================================================
-- 清空模拟器产出的业务数据（仅保留 animals 个体档案与项圈绑定）
-- ============================================================
-- 用途：链路修复后需要重新回放时，先清空旧数据，避免新旧数据混杂。
--       clear（本脚本） → 启动 Python + 后端 → POST /api/simulator/backfill
--
-- 保留：animals           个体档案 + device_code 项圈绑定（回放的硬前提，必须保留）
-- 清空：sensor_data       原始传感数据
--       posture_results   姿态识别结果
--       behavior_results  行为分析结果
--       location_tracks   定位轨迹
--       step_counts       步数统计
--       health_status     健康评估
--       alert_records     告警记录
--
-- 执行：
--   sqlcmd -S localhost,1433 -U sa -P <密码> -d yunmu_db -i clear_simulated_data.sql
--
-- 注意：使用 DELETE 而非 TRUNCATE。若表间存在外键约束，TRUNCATE 会直接失败；
--       DELETE 不受此限制（代价是自增列不重置，对演示无影响）。
-- ============================================================

SET NOCOUNT ON;

DELETE FROM alert_records;
DELETE FROM health_status;
DELETE FROM step_counts;
DELETE FROM location_tracks;
DELETE FROM behavior_results;
DELETE FROM posture_results;
DELETE FROM sensor_data;

PRINT '--- 清理结果（animals 应保持非 0） ---';
SELECT 'animals'          AS table_name, COUNT(*) AS rows_left FROM animals
UNION ALL SELECT 'sensor_data',      COUNT(*) FROM sensor_data
UNION ALL SELECT 'posture_results',  COUNT(*) FROM posture_results
UNION ALL SELECT 'behavior_results', COUNT(*) FROM behavior_results
UNION ALL SELECT 'location_tracks',  COUNT(*) FROM location_tracks
UNION ALL SELECT 'step_counts',      COUNT(*) FROM step_counts
UNION ALL SELECT 'health_status',    COUNT(*) FROM health_status
UNION ALL SELECT 'alert_records',    COUNT(*) FROM alert_records;
