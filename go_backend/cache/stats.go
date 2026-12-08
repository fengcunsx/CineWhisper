package cache

import (
	"context"
	"sync/atomic"
	"time"

	"movieAGI/go_backend/redis"
)

// statsCollector 监控统计实现
type statsCollector struct {
	hits   int64
	misses int64
}

var statsInstance *statsCollector

// InitStats 初始化监控统计
func InitStats() {
	statsInstance = &statsCollector{}
}

// GetStatsInstance 获取统计实例
func GetStatsInstance() *statsCollector {
	if statsInstance == nil {
		statsInstance = &statsCollector{}
	}
	return statsInstance
}

func (s *statsCollector) IncrHit() {
	atomic.AddInt64(&s.hits, 1)
}

func (s *statsCollector) IncrMiss() {
	atomic.AddInt64(&s.misses, 1)
}

func (s *statsCollector) GetHitRate() float64 {
	hits := atomic.LoadInt64(&s.hits)
	misses := atomic.LoadInt64(&s.misses)
	total := hits + misses
	if total == 0 {
		return 0
	}
	return float64(hits) / float64(total)
}

func (s *statsCollector) GetStats() *Stats {
	return &Stats{
		Hits:    atomic.LoadInt64(&s.hits),
		Misses:  atomic.LoadInt64(&s.misses),
		HitRate: s.GetHitRate(),
	}
}

// GetPendingLen 从 Redis 获取 pending 队列长度
func (s *statsCollector) GetPendingLen(ctx context.Context) (int64, error) {
	client := redis.GetClient()
	if client == nil {
		return 0, nil
	}

	// SCAN 获取所有 pending key
	var totalLen int64
	iter := client.Scan(ctx, 0, "movie:pending:*", 100).Iterator()
	for iter.Next(ctx) {
		totalLen++
	}

	return totalLen, nil
}

// RecordToRedis 定期将统计数据写入 Redis（可选，用于监控聚合）
func (s *statsCollector) RecordToRedis(ctx context.Context) error {
	client := redis.GetClient()
	if client == nil {
		return nil
	}

	stats := s.GetStats()
	pipe := client.Pipeline()
	pipe.Set(ctx, "cache:stats:hits", stats.Hits, time.Hour)
	pipe.Set(ctx, "cache:stats:misses", stats.Misses, time.Hour)
	pipe.Set(ctx, "cache:stats:hitrate", stats.HitRate, time.Hour)
	_, err := pipe.Exec(ctx)
	return err
}