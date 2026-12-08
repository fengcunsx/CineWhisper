package src

import (
	"context"
	"gorm.io/gorm"
	"time"
)

// TopK 评分排行榜查询 - 使用 MovieDetails 预计算的 AvgRating
// offset: 偏移量，page * limit
func TopK(k int, offset int, db *gorm.DB, ctx context.Context) ([]int, error) {
	ctx, cancel := context.WithTimeout(ctx, time.Second*60)
	defer cancel()
	ids := make([]int, 0, k)
	err := db.WithContext(ctx).Model(MovieDetails{}).
		Where("rating_count > 0").
		Order("avg_rating desc").
		Offset(offset).
		Limit(k).
		Pluck("id", &ids).Error
	if err != nil {
		return nil, err
	}
	return ids, nil
}

// HotK 热度排行榜查询 - 使用 MovieDetails 预计算的 RatingCount
func HotK(k int, offset int, db *gorm.DB, ctx context.Context) ([]int, error) {
	ctx, cancel := context.WithTimeout(ctx, time.Second*60)
	defer cancel()
	ids := make([]int, 0, k)
	err := db.WithContext(ctx).Model(MovieDetails{}).
		Where("rating_count > 0").
		Order("rating_count desc").
		Offset(offset).
		Limit(k).
		Pluck("id", &ids).Error
	if err != nil {
		return nil, err
	}
	return ids, nil
}
