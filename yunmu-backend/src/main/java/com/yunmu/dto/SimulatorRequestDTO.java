package com.yunmu.dto;

import lombok.Data;

import java.util.List;

/**
 * 数据模拟器启动参数。
 */
@Data
public class SimulatorRequestDTO {

    /** 项圈编号列表，为空则使用后端配置的默认项圈 */
    private List<String> codes;

    /** 上报间隔（毫秒），最小 500，默认 5000 */
    private Long intervalMs;

    /** 自动停止时长（秒），<=0 或不传表示不自动停止 */
    private Long durationSeconds;

    /** 每包注入异常的概率 0~1，默认 0.06；传 0 表示只发正常数据 */
    private Double anomalyRate;

    /** 起始纬度（可选，不传则取该动物最近一次位置） */
    private Double baseLatitude;

    /** 起始经度（可选） */
    private Double baseLongitude;

    /**
     * 历史回放：回填过去多少小时的数据（供 /backfill 使用）。
     * 默认 24，可选范围 1~168（7 天）。
     */
    private Integer backfillHours;

    /**
     * 历史回放：采样间隔（秒）。默认 300（5 分钟），可选范围 30~3600。
     * 间隔越小、回放时长越长，数据点越多（每设备上限 3000 点）。
     */
    private Integer backfillIntervalSeconds;
}
