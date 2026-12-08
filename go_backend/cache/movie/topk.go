package movie

import (
	"context"
	"fmt"
	"log"
	"strconv"

	"movieAGI/go_backend/models/movies"
	"movieAGI/go_backend/models/movies/src"
	"movieAGI/go_backend/redis"

	goRedis "github.com/redis/go-redis/v9"
)

const (
	TopkRatingKey = "movie:topk:rating"
	TopkHotKey    = "movie:topk:hot"
	DefaultTopkK  = 100
)

// TopkCache TopK/HotK 缓存实现
type TopkCache struct {
	k int
}

// NewTopkCache 创建 TopkCache
func NewTopkCache() *TopkCache {
	return &TopkCache{
		k: DefaultTopkK,
	}
}

// SetK 设置默认 K
func (t *TopkCache) SetK(k int) {
	t.k = k
}

// GetTopK 获取评分 TopK
func (t *TopkCache) GetTopK(ctx context.Context, k int) ([]int, error) {
	client := redis.GetClient()
	if client == nil {
		return nil, nil
	}

	if k <= 0 {
		k = t.k
	}

	// 从 Redis ZSET 获取
	results, err := client.ZRevRange(ctx, TopkRatingKey, 0, int64(k-1)).Result()
	if err != nil || len(results) == 0 {
		return nil, err
	}

	// 转换 string to int
	ids := make([]int, 0, len(results))
	for _, r := range results {
		id, err := strconv.Atoi(r)
		if err == nil {
			ids = append(ids, id)
		}
	}

	return ids, nil
}

// GetHotK 获取热度 TopK
func (t *TopkCache) GetHotK(ctx context.Context, k int) ([]int, error) {
	client := redis.GetClient()
	if client == nil {
		return nil, nil
	}

	if k <= 0 {
		k = t.k
	}

	// 从 Redis ZSET 获取
	results, err := client.ZRevRange(ctx, TopkHotKey, 0, int64(k-1)).Result()
	if err != nil || len(results) == 0 {
		return nil, err
	}

	// 转换 string to int
	ids := make([]int, 0, len(results))
	for _, r := range results {
		id, err := strconv.Atoi(r)
		if err == nil {
			ids = append(ids, id)
		}
	}

	return ids, nil
}

// RefreshTopK 刷新 TopK 数据
func (t *TopkCache) RefreshTopK(ctx context.Context) error {
	client := redis.GetClient()
	if client == nil {
		log.Println("[TopkCache] Redis client is nil!")
		return fmt.Errorf("redis client is nil")
	}

	log.Printf("[TopkCache] Starting refresh, k=%d", t.k)

	// 1. 查询 PG 获取 TopK
	ratingTopK, err := src.TopK(t.k, 0, movies.DefaultDB, ctx)
	if err != nil {
		log.Printf("[TopkCache] Failed to get rating TopK: %v", err)
		return err
	}
	log.Printf("[TopkCache] Got %d rating TopK items", len(ratingTopK))

	hotTopK, err := src.HotK(t.k, 0, movies.DefaultDB, ctx)
	if err != nil {
		log.Printf("[TopkCache] Failed to get hot TopK: %v", err)
		return err
	}
	log.Printf("[TopkCache] Got %d hot TopK items", len(hotTopK))

	// 2. 更新 Redis ZSET
	pipe := client.Pipeline()

	// 先删除旧的
	pipe.Del(ctx, TopkRatingKey)
	pipe.Del(ctx, TopkHotKey)

	// 添加新的 rating topk
	for i, id := range ratingTopK {
		score := float64(len(ratingTopK) - i)
		pipe.ZAdd(ctx, TopkRatingKey, goRedis.Z{Score: score, Member: strconv.Itoa(id)})
	}

	// 添加新的 hot topk
	for i, id := range hotTopK {
		score := float64(len(hotTopK) - i)
		pipe.ZAdd(ctx, TopkHotKey, goRedis.Z{Score: score, Member: strconv.Itoa(id)})
	}

	_, err = pipe.Exec(ctx)
	if err != nil {
		log.Printf("[TopkCache] Failed to write to Redis: %v", err)
	} else {
		log.Printf("[TopkCache] Successfully wrote TopK to Redis")
	}
	return err
}

// RefreshTopKFromResults 从给定的结果刷新（供外部调用时传入数据）
func (t *TopkCache) RefreshTopKFromResults(ctx context.Context, ratingTopK, hotTopK []int) error {
	client := redis.GetClient()
	if client == nil {
		return nil
	}

	pipe := client.Pipeline()

	// 先删除旧的
	pipe.Del(ctx, TopkRatingKey)
	pipe.Del(ctx, TopkHotKey)

	// 添加新的 rating topk
	for i, id := range ratingTopK {
		score := float64(len(ratingTopK) - i)
		pipe.ZAdd(ctx, TopkRatingKey, goRedis.Z{Score: score, Member: strconv.Itoa(id)})
	}

	// 添加新的 hot topk
	for i, id := range hotTopK {
		score := float64(len(hotTopK) - i)
		pipe.ZAdd(ctx, TopkHotKey, goRedis.Z{Score: score, Member: strconv.Itoa(id)})
	}

	_, err := pipe.Exec(ctx)
	return err
}
