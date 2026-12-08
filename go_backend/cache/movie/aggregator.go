package movie

import (
	"context"
	"log"
	"sync"
	"time"

	"movieAGI/go_backend/models/movies"
	"movieAGI/go_backend/redis"
)

// Aggregator 评分聚合器
type Aggregator struct {
	pendingCache *PendingCache
	detailCache  *DetailCache
	topkCache    *TopkCache

	interval  time.Duration
	threshold int // count 阈值，超过则优先处理
	stopCh    chan struct{}
	wg        sync.WaitGroup
	running   bool
	mu        sync.Mutex
}

// NewAggregator 创建聚合器
func NewAggregator(pending *PendingCache, detail *DetailCache, topk *TopkCache) *Aggregator {
	return &Aggregator{
		pendingCache: pending,
		detailCache:  detail,
		topkCache:    topk,
		interval:     30 * time.Second, // 默认 30 秒
		threshold:    50,               // 默认超过 50 条评分则优先
		stopCh:       make(chan struct{}),
	}
}

// SetInterval 设置聚合间隔
func (a *Aggregator) SetInterval(d time.Duration) {
	a.interval = d
}

// SetThreshold 设置阈值
func (a *Aggregator) SetThreshold(count int) {
	a.threshold = count
}

// Start 启动聚合任务
func (a *Aggregator) Start(ctx context.Context) {
	a.mu.Lock()
	if a.running {
		a.mu.Unlock()
		return
	}
	a.running = true
	a.mu.Unlock()

	a.wg.Add(1)
	go a.run(ctx)
	log.Println("[Aggregator] Started")
}

// Stop 停止聚合任务
func (a *Aggregator) Stop() {
	a.mu.Lock()
	if !a.running {
		a.mu.Unlock()
		return
	}
	a.running = false
	a.mu.Unlock()

	close(a.stopCh)
	a.wg.Wait()
	log.Println("[Aggregator] Stopped")
}

func (a *Aggregator) run(ctx context.Context) {
	defer a.wg.Done()

	ticker := time.NewTicker(a.interval)
	defer ticker.Stop()

	for {
		select {
		case <-ticker.C:
			a.RunAggregation(ctx)
		case <-a.stopCh:
			return
		case <-ctx.Done():
			return
		}
	}
}

// RunAggregation 执行一次聚合
func (a *Aggregator) RunAggregation(ctx context.Context) error {
	// 1. 获取所有 pending 数据
	pendingMap, err := a.pendingCache.GetAllPending(ctx)
	if err != nil {
		log.Printf("[Aggregator] GetAllPending error: %v", err)
		return err
	}

	if len(pendingMap) == 0 {
		log.Printf("[Aggregator] No pending ratings to process")
		return nil
	}

	log.Printf("[Aggregator] Processing %d movies with pending ratings", len(pendingMap))

	// 2. 按阈值分组，高优先级的先处理
	var highPriority []int
	var normal []int
	for movieID, pd := range pendingMap {
		if pd.Count >= a.threshold {
			highPriority = append(highPriority, movieID)
		} else {
			normal = append(normal, movieID)
		}
	}

	// 3. 处理所有 pending
	allMovies := append(highPriority, normal...)
	processed := 0
	failed := 0

	for _, movieID := range allMovies {
		pd := pendingMap[movieID]
		if pd == nil {
			continue
		}
		if pd.Count == 0 && pd.Sum == 0 {
			_ = a.pendingCache.Clear(ctx, movieID)
			continue
		}
		err := a.aggregateSingle(ctx, movieID, pd.Sum, pd.Count)
		if err != nil {
			failed++
			log.Printf("[Aggregator] Failed to aggregate movie %d: %v", movieID, err)
			continue
		}

		// 清理 pending
		_ = a.pendingCache.Clear(ctx, movieID)
		processed++
	}

	// 4. 刷新 TopK
	if processed > 0 {
		if err := a.topkCache.RefreshTopK(ctx); err != nil {
			log.Printf("[Aggregator] RefreshTopK error: %v", err)
		}

		// 5. 清理受影响的 detail 缓存
		for movieID := range pendingMap {
			_ = a.detailCache.DelDetail(ctx, movieID)
		}
	}

	log.Printf("[Aggregator] Done: processed=%d, failed=%d", processed, failed)
	return nil
}

// aggregateSingle 单个电影的聚合计算
func (a *Aggregator) aggregateSingle(ctx context.Context, movieID int, pendingSum float64, pendingCount int) error {
	client := redis.GetClient()
	if client == nil {
		return nil
	}

	// 1. 从 PG 读取当前 moviedetails
	var result struct {
		AvgRating   float64
		RatingCount int
	}
	err := movies.DefaultDB.WithContext(ctx).
		Table("moviedetails").
		Select("avg_rating, rating_count").
		Where("id = ?", movieID).
		Scan(&result).Error
	if err != nil {
		return err
	}

	// 2. 计算新值
	var newAvg float64
	var newCount int

	if pendingCount > 0 {
		// 新评分：需要聚合计算
		if result.RatingCount > 0 {
			newCount = result.RatingCount + pendingCount
			newAvg = (result.AvgRating*float64(result.RatingCount) + pendingSum) / float64(newCount)
		} else {
			// 没有任何评分的情况
			newCount = pendingCount
			newAvg = pendingSum / float64(newCount)
		}
	} else {
		// 更新评分（count=0，pendingSum 是 delta）：PG已直接更新最新评分，
		// 但 moviedetails.avg_rating 需要用 delta 调整
		// 公式：newAvg = oldAvg + delta / oldCount
		if result.RatingCount > 0 {
			newCount = result.RatingCount
			newAvg = result.AvgRating + pendingSum/float64(result.RatingCount)
		} else {
			// 没有历史评分，无法计算
			newCount = result.RatingCount
			newAvg = result.AvgRating
		}
	}

	// 3. 更新 PG
	err = movies.DefaultDB.WithContext(ctx).
		Table("moviedetails").
		Where("id = ?", movieID).
		Updates(map[string]interface{}{
			"avg_rating":   newAvg,
			"rating_count": newCount,
		}).Error

	return err
}

// ForceRun 手动触发一次聚合（用于测试或管理接口）
func (a *Aggregator) ForceRun(ctx context.Context) error {
	return a.RunAggregation(ctx)
}
