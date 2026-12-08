package movie

import (
	"context"
	"encoding/json"
	"strconv"
	"time"

	"movieAGI/go_backend/models/movies"
	"movieAGI/go_backend/models/movies/src"
	"movieAGI/go_backend/redis"
)

// MovieDetail 电影详情缓存结构（定义在 movie 包避免循环导入）
type MovieDetail struct {
	ID           int
	Title        string
	Overview     string
	AvgRating    float64
	RatingCount  int
	Genres       string // JSON
	Actors       string // JSON
	Directors    string // JSON
	ReleaseDate  string
	Popularity   float64
	CachedAt     time.Time
}

const (
	DetailKeyPrefix = "movie:detail:"
	DefaultDetailTTL = time.Hour // 默认 1 小时
)

// DetailCache 电影详情缓存实现
type DetailCache struct {
	ttl time.Duration
}

// NewDetailCache 创建详情缓存
func NewDetailCache() *DetailCache {
	return &DetailCache{
		ttl: DefaultDetailTTL,
	}
}

// SetTTL 设置 TTL
func (d *DetailCache) SetTTL(ttl time.Duration) {
	d.ttl = ttl
}

// GetDetail 获取电影详情
func (d *DetailCache) GetDetail(ctx context.Context, movieID int) (*MovieDetail, error) {
	client := redis.GetClient()
	if client == nil {
		return nil, nil
	}

	key := DetailKeyPrefix + strconv.Itoa(movieID)
	data, err := client.HGetAll(ctx, key).Result()
	if err != nil {
		return nil, err
	}

	if len(data) == 0 {
		return nil, nil // cache miss
	}

	// 解析数据
	detail := &MovieDetail{
		ID: movieID,
	}

	if title, ok := data["title"]; ok {
		detail.Title = title
	}
	if overview, ok := data["overview"]; ok {
		detail.Overview = overview
	}
	if avgRating, ok := data["avg_rating"]; ok {
		detail.AvgRating, _ = strconv.ParseFloat(avgRating, 64)
	}
	if ratingCount, ok := data["rating_count"]; ok {
		detail.RatingCount, _ = strconv.Atoi(ratingCount)
	}
	if genres, ok := data["genres"]; ok {
		detail.Genres = genres
	}
	if actors, ok := data["actors"]; ok {
		detail.Actors = actors
	}
	if directors, ok := data["directors"]; ok {
		detail.Directors = directors
	}
	if releaseDate, ok := data["release_date"]; ok {
		detail.ReleaseDate = releaseDate
	}
	if popularity, ok := data["popularity"]; ok {
		detail.Popularity, _ = strconv.ParseFloat(popularity, 64)
	}
	if cachedAt, ok := data["cached_at"]; ok {
		detail.CachedAt, _ = time.Parse(time.RFC3339, cachedAt)
	}

	return detail, nil
}

// SetDetail 设置电影详情缓存
func (d *DetailCache) SetDetail(ctx context.Context, movieID int, detail *MovieDetail, ttl time.Duration) error {
	client := redis.GetClient()
	if client == nil {
		return nil
	}

	if ttl == 0 {
		ttl = d.ttl
	}

	key := DetailKeyPrefix + strconv.Itoa(movieID)
	if detail.CachedAt.IsZero() {
		detail.CachedAt = time.Now()
	}

	pipe := client.Pipeline()
	pipe.HSet(ctx, key, map[string]interface{}{
		"title":         detail.Title,
		"overview":      detail.Overview,
		"avg_rating":    detail.AvgRating,
		"rating_count":  detail.RatingCount,
		"genres":        detail.Genres,
		"actors":        detail.Actors,
		"directors":     detail.Directors,
		"release_date":  detail.ReleaseDate,
		"popularity":    detail.Popularity,
		"cached_at":     detail.CachedAt.Format(time.RFC3339),
	})
	pipe.Expire(ctx, key, ttl)
	_, err := pipe.Exec(ctx)
	return err
}

// DelDetail 删除电影详情缓存
func (d *DetailCache) DelDetail(ctx context.Context, movieID int) error {
	client := redis.GetClient()
	if client == nil {
		return nil
	}

	key := DetailKeyPrefix + strconv.Itoa(movieID)
	return client.Del(ctx, key).Err()
}

// LoadFromPG 从 PG 加载并回填缓存
func (d *DetailCache) LoadFromPG(ctx context.Context, movieID int) (*MovieDetail, error) {
	// 从 PG 读取
	var md src.MovieDetails
	err := movies.DefaultDB.WithContext(ctx).Where("id = ?", movieID).First(&md).Error
	if err != nil {
		return nil, err
	}

	// 构建缓存数据结构
	detail := &MovieDetail{
		ID:           int(md.ID),
		Title:        md.Title,
		Overview:     md.Overview,
		AvgRating:    md.AvgRating,
		RatingCount:  md.RatingCount,
		Popularity:   md.PopularityScore,
		ReleaseDate:  md.ReleaseDate.String(),
	}

	// 序列化 JSON 字段
	if genres, err := json.Marshal(md.Genres); err == nil {
		detail.Genres = string(genres)
	}
	if actors, err := json.Marshal(md.Actors); err == nil {
		detail.Actors = string(actors)
	}
	if directors, err := json.Marshal(md.Directors); err == nil {
		detail.Directors = string(directors)
	}

	// 回填缓存
	_ = d.SetDetail(ctx, movieID, detail, d.ttl)

	return detail, nil
}
