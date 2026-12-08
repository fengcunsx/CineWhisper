package cache

import (
	"context"
	"log"
	"time"

	"movieAGI/go_backend/cache/movie"
	"movieAGI/go_backend/cache/session"
	"movieAGI/go_backend/config"
	"movieAGI/go_backend/redis"
)

// Global 全局缓存实例
var Global *CacheInstance

// CacheInstance 所有缓存模块的组合
type CacheInstance struct {
	movie   *movieCacheImpl
	session *sessionCacheImpl
	stats   *statsCacheImpl

	aggregator *movie.Aggregator
	warmuper  *Warmuper
}

// movieCacheImpl 电影缓存接口实现
type movieCacheImpl struct {
	detail *movie.DetailCache
	topk   *movie.TopkCache
	bloom  *movie.BloomCache
	pending *movie.PendingCache
}

func (m *movieCacheImpl) GetDetail(ctx context.Context, movieID int) (*movie.MovieDetail, error) {
	// 先查缓存
	detail, err := m.detail.GetDetail(ctx, movieID)
	if err != nil {
		return nil, err
	}
	if detail != nil {
		return detail, nil
	}

	// 缓存未命中，从 PG 加载
	newDetail, err := m.detail.LoadFromPG(ctx, movieID)
	if err != nil {
		return nil, err
	}

	// 记录 miss
	stats := GetStatsInstance()
	stats.IncrMiss()

	return newDetail, nil
}

func (m *movieCacheImpl) SetDetail(ctx context.Context, movieID int, detail *movie.MovieDetail, ttl time.Duration) error {
	return m.detail.SetDetail(ctx, movieID, detail, ttl)
}

func (m *movieCacheImpl) DelDetail(ctx context.Context, movieID int) error {
	return m.detail.DelDetail(ctx, movieID)
}

func (m *movieCacheImpl) GetTopK(ctx context.Context, k int) ([]int, error) {
	ids, err := m.topk.GetTopK(ctx, k)
	if err != nil || len(ids) == 0 {
		// 缓存未命中，触发刷新
		if err := m.topk.RefreshTopK(ctx); err != nil {
			return nil, err
		}
		ids, err = m.topk.GetTopK(ctx, k)
	}
	if err != nil {
		return nil, err
	}

	stats := GetStatsInstance()
	if len(ids) > 0 {
		stats.IncrHit()
	} else {
		stats.IncrMiss()
	}

	return ids, nil
}

func (m *movieCacheImpl) GetHotK(ctx context.Context, k int) ([]int, error) {
	ids, err := m.topk.GetHotK(ctx, k)
	if err != nil || len(ids) == 0 {
		if err := m.topk.RefreshTopK(ctx); err != nil {
			return nil, err
		}
		ids, err = m.topk.GetHotK(ctx, k)
	}
	if err != nil {
		return nil, err
	}

	stats := GetStatsInstance()
	if len(ids) > 0 {
		stats.IncrHit()
	} else {
		stats.IncrMiss()
	}

	return ids, nil
}

func (m *movieCacheImpl) RefreshTopK(ctx context.Context) error {
	return m.topk.RefreshTopK(ctx)
}

func (m *movieCacheImpl) MayExist(movieID int) bool {
	return m.bloom.MayExist(movieID)
}

func (m *movieCacheImpl) RebuildBloom(ctx context.Context) error {
	return m.bloom.Rebuild(ctx)
}

// sessionCacheImpl Session 缓存接口实现
type sessionCacheImpl struct {
	allocator *session.Allocator
}

func (s *sessionCacheImpl) Alloc(ctx context.Context, userID string) (int64, error) {
	return s.allocator.Alloc(ctx, userID)
}

func (s *sessionCacheImpl) GetNext(ctx context.Context, userID string) (int64, error) {
	return s.allocator.GetNext(ctx, userID)
}

func (s *sessionCacheImpl) Restore(ctx context.Context, userID string) (int64, error) {
	return s.allocator.Restore(ctx, userID)
}

// statsCacheImpl 统计缓存接口实现
type statsCacheImpl struct{}

func (s *statsCacheImpl) IncrHit() {
	stats := GetStatsInstance()
	stats.IncrHit()
}

func (s *statsCacheImpl) IncrMiss() {
	stats := GetStatsInstance()
	stats.IncrMiss()
}

func (s *statsCacheImpl) GetHitRate() float64 {
	stats := GetStatsInstance()
	return stats.GetHitRate()
}

func (s *statsCacheImpl) GetStats() *Stats {
	stats := GetStatsInstance()
	return stats.GetStats()
}

// Init 初始化全局缓存
func Init(cfg *config.Config) error {
	// 初始化 Redis 连接
	if err := redis.Init(cfg); err != nil {
		log.Printf("[Cache] Warning: Redis connection failed: %v (cache disabled)", err)
		// 不返回错误，允许降级运行
	}

	// 初始化统计
	InitStats()

	// 创建各模块实例
	detailCache := movie.NewDetailCache()
	topkCache := movie.NewTopkCache()
	bloomCache := movie.NewBloomCache()
	pendingCache := movie.NewPendingCache()
	allocator := session.NewAllocator()

	// 创建聚合器
	aggregator := movie.NewAggregator(pendingCache, detailCache, topkCache)

	// 创建预热器
	warmuper := NewWarmuper(detailCache, topkCache, bloomCache)

	// 创建全局缓存实例
	Global = &CacheInstance{
		movie: &movieCacheImpl{
			detail:  detailCache,
			topk:    topkCache,
			bloom:   bloomCache,
			pending: pendingCache,
		},
		session: &sessionCacheImpl{
			allocator: allocator,
		},
		stats:     &statsCacheImpl{},
		aggregator: aggregator,
		warmuper:  warmuper,
	}

	log.Println("[Cache] Initialized")
	return nil
}

// StartAggregator 启动聚合任务
func (c *CacheInstance) StartAggregator(ctx context.Context) {
	if c.aggregator != nil {
		c.aggregator.Start(ctx)
	}
}

// StopAggregator 停止聚合任务
func (c *CacheInstance) StopAggregator() {
	if c.aggregator != nil {
		c.aggregator.Stop()
	}
}

// WarmUp 执行预热
func (c *CacheInstance) WarmUp(ctx context.Context) error {
	if c.warmuper != nil {
		return c.warmuper.WarmUp(ctx)
	}
	return nil
}

// Movie 返回电影缓存
func (c *CacheInstance) Movie() MovieCache {
	return c.movie
}

// Pending 返回 pending 缓存
func (c *CacheInstance) Pending() PendingCache {
	return c.movie.pending
}

// Session 返回 session 缓存
func (c *CacheInstance) Session() SessionCache {
	return c.session
}

// Stats 返回统计缓存
func (c *CacheInstance) Stats() StatsCache {
	return c.stats
}

// Close 关闭缓存
func (c *CacheInstance) Close() error {
	c.StopAggregator()
	return redis.Close()
}
