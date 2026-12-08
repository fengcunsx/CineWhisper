package cache

import (
	"context"
	"time"

	"movieAGI/go_backend/cache/movie"
)

// ==================== 接口定义 ====================

// MovieCache 电影缓存接口
type MovieCache interface {
	// 详情操作
	GetDetail(ctx context.Context, movieID int) (*movie.MovieDetail, error)
	SetDetail(ctx context.Context, movieID int, detail *movie.MovieDetail, ttl time.Duration) error
	DelDetail(ctx context.Context, movieID int) error

	// TopK 操作
	GetTopK(ctx context.Context, k int) ([]int, error)
	GetHotK(ctx context.Context, k int) ([]int, error)
	RefreshTopK(ctx context.Context) error

	// 布隆过滤器
	MayExist(movieID int) bool
	RebuildBloom(ctx context.Context) error
}

// PendingCache 评分待聚合缓存接口
type PendingCache interface {
	Incr(ctx context.Context, movieID int, sum float64, count int) error
	UpdatePending(ctx context.Context, movieID int, delta float64) error
	GetAllPending(ctx context.Context) (map[int]*movie.PendingData, error)
	Clear(ctx context.Context, movieID int) error
	GetLen(ctx context.Context) (int64, error)
}

// SessionCache Session ID 缓存接口
type SessionCache interface {
	Alloc(ctx context.Context, userID string) (int64, error)
	GetNext(ctx context.Context, userID string) (int64, error)
	Restore(ctx context.Context, userID string) (int64, error)
}

// StatsCache 监控统计接口
type StatsCache interface {
	IncrHit()
	IncrMiss()
	GetHitRate() float64
	GetStats() *Stats
}

// Stats 统计数据结构
type Stats struct {
	Hits       int64
	Misses     int64
	HitRate    float64
	PendingLen int64
}

// Cache 全局缓存实例接口
type Cache interface {
	Movie() MovieCache
	Pending() PendingCache
	Session() SessionCache
	Stats() StatsCache
}