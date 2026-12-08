package movie

import (
	"context"
	"strconv"

	"movieAGI/go_backend/redis"
)

// PendingData 待聚合评分数据
type PendingData struct {
	MovieID int
	Sum     float64
	Count   int
}

const (
	PendingKeyPrefix = "movie:pending:"
)

// PendingCache 评分待聚合缓存实现
type PendingCache struct{}

func NewPendingCache() *PendingCache {
	return &PendingCache{}
}

// Incr 增加待聚合评分
// 写入格式: movie:pending:{movie_id} -> HASH { sum: float64, count: int }
func (p *PendingCache) Incr(ctx context.Context, movieID int, sum float64, count int) error {
	client := redis.GetClient()
	if client == nil {
		return nil
	}

	key := PendingKeyPrefix + strconv.Itoa(movieID)
	pipe := client.Pipeline()
	pipe.HIncrByFloat(ctx, key, "sum", sum)
	pipe.HIncrBy(ctx, key, "count", int64(count))
	_, err := pipe.Exec(ctx)
	return err
}

// UpdatePending 更新待聚合评分（用于评分修改，只更新差值，不增加count）
// delta = newScore - oldScore
func (p *PendingCache) UpdatePending(ctx context.Context, movieID int, delta float64) error {
	client := redis.GetClient()
	if client == nil {
		return nil
	}

	key := PendingKeyPrefix + strconv.Itoa(movieID)
	// 只更新 sum，不更新 count
	_, err := client.HIncrByFloat(ctx, key, "sum", delta).Result()
	_, err = client.HIncrBy(ctx, key, "count", 0).Result()
	return err
}

// GetAllPending 获取所有待聚合的电影评分
func (p *PendingCache) GetAllPending(ctx context.Context) (map[int]*PendingData, error) {
	client := redis.GetClient()
	if client == nil {
		return nil, nil
	}

	result := make(map[int]*PendingData)
	iter := client.Scan(ctx, 0, PendingKeyPrefix+"*", 100).Iterator()
	for iter.Next(ctx) {
		key := iter.Val()
		// 提取 movie_id
		movieID := parseMovieID(key)
		if movieID <= 0 {
			continue
		}

		data, err := client.HGetAll(ctx, key).Result()
		if err != nil {
			continue
		}

		if len(data) == 0 {
			continue
		}

		pd := &PendingData{
			MovieID: movieID,
		}

		if sum, ok := data["sum"]; ok {
			pd.Sum, _ = strconv.ParseFloat(sum, 64)
		}
		if count, ok := data["count"]; ok {
			pd.Count, _ = strconv.Atoi(count)
		}

		// 包含所有有待聚合数据的条目
		// count>0: 新评分，需要聚合
		// count=0: 更新评分
		result[movieID] = pd
	}

	return result, nil
}

// Clear 清理单个电影的 pending 数据
func (p *PendingCache) Clear(ctx context.Context, movieID int) error {
	client := redis.GetClient()
	if client == nil {
		return nil
	}

	key := PendingKeyPrefix + strconv.Itoa(movieID)
	return client.Del(ctx, key).Err()
}

// GetLen 获取 pending 队列长度（有多少个电影有待聚合评分）
func (p *PendingCache) GetLen(ctx context.Context) (int64, error) {
	client := redis.GetClient()
	if client == nil {
		return 0, nil
	}

	var count int64
	iter := client.Scan(ctx, 0, PendingKeyPrefix+"*", 100).Iterator()
	for iter.Next(ctx) {
		count++
	}

	return count, nil
}

// parseMovieID 从 key 中提取 movie_id
func parseMovieID(key string) int {
	// key 格式: movie:pending:{movie_id}
	if len(key) < len(PendingKeyPrefix) {
		return 0
	}
	id, err := strconv.Atoi(key[len(PendingKeyPrefix):])
	if err != nil {
		return 0
	}
	return id
}
