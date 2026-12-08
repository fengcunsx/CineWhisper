package cache

import (
	"context"
	"log"
	"sync"
	"time"

	"movieAGI/go_backend/cache/movie"
)

// Warmuper 预热器
type Warmuper struct {
	detailCache *movie.DetailCache
	topkCache   *movie.TopkCache
	bloomCache  *movie.BloomCache

	mu     sync.Mutex
	running bool
}

// NewWarmuper 创建预热器
func NewWarmuper(detail *movie.DetailCache, topk *movie.TopkCache, bloom *movie.BloomCache) *Warmuper {
	return &Warmuper{
		detailCache: detail,
		topkCache:   topk,
		bloomCache:  bloom,
	}
}

// WarmUp 执行预热
func (w *Warmuper) WarmUp(ctx context.Context) error {
	w.mu.Lock()
	if w.running {
		w.mu.Unlock()
		return nil
	}
	w.running = true
	w.mu.Unlock()

	defer func() {
		w.mu.Lock()
		w.running = false
		w.mu.Unlock()
	}()

	log.Println("[Warmup] Starting cache warmup...")

	// 1. 预热 TopK/HotK
	if err := w.warmupTopK(ctx); err != nil {
		log.Printf("[Warmup] Warning: failed to warmup TopK: %v", err)
	}

	// 2. 重建布隆过滤器
	if err := w.warmupBloom(ctx); err != nil {
		log.Printf("[Warmup] Warning: failed to warmup Bloom: %v", err)
	}

	log.Println("[Warmup] Cache warmup completed")
	return nil
}

// WarmupTopK 预热 TopK 缓存
func (w *Warmuper) warmupTopK(ctx context.Context) error {
	log.Println("[Warmup] Loading TopK/HotK into cache...")

	start := time.Now()
	if err := w.topkCache.RefreshTopK(ctx); err != nil {
		return err
	}

	log.Printf("[Warmup] TopK/HotK loaded in %v", time.Since(start))
	return nil
}

// WarmupBloom 预热布隆过滤器
func (w *Warmuper) warmupBloom(ctx context.Context) error {
	log.Println("[Warmup] Rebuilding bloom filter...")

	start := time.Now()
	if err := w.bloomCache.Rebuild(ctx); err != nil {
		return err
	}

	log.Printf("[Warmup] Bloom filter rebuilt in %v", time.Since(start))
	return nil
}

// WarmupDetail 预热指定电影的详情（可选，按需调用）
func (w *Warmuper) WarmupDetail(ctx context.Context, movieIDs []int) error {
	if len(movieIDs) == 0 {
		return nil
	}

	log.Printf("[Warmup] Loading %d movie details into cache...", len(movieIDs))

	start := time.Now()
	loaded := 0

	for _, id := range movieIDs {
		_, err := w.detailCache.LoadFromPG(ctx, id)
		if err == nil {
			loaded++
		}
	}

	log.Printf("[Warmup] Loaded %d/%d movie details in %v", loaded, len(movieIDs), time.Since(start))
	return nil
}

// IsRunning 返回是否正在预热
func (w *Warmuper) IsRunning() bool {
	w.mu.Lock()
	defer w.mu.Unlock()
	return w.running
}
