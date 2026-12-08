package src

import (
	"context"
	"errors"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
	"time"
)

type Rating struct {
	UserId      uint    `gorm:"not null;index;primary_key;uniqueIndex:idx_user_movie"`
	MovieId     uint    `gorm:"not null;index;primary_key;uniqueIndex:idx_user_movie"`
	RatingScore float32 `gorm:"not null"`
	Time        time.Time

	User  User  `gorm:"foreignKey:UserId;constraint:OnUpdate:CASCADE,OnDelete:CASCADE;"`
	Movie Movie `gorm:"foreignKey:MovieId;constraint:OnUpdate:CASCADE,OnDelete:CASCADE;"`
}
type Agg struct {
	AvgRating float64 `gorm:"column:avg_rating"`
	NRate     int     `gorm:"column:n_rate"` // COUNT 返回 int64 更安全
}

// 提交评分
func CommitRating(ratings []*Rating, tx *gorm.DB) error {
	t := time.Now()

	for _, rating := range ratings {
		rating.Time = t
	}

	// 使用批量插入优化性能，避免单条插入的开销
	result := tx.Clauses(clause.OnConflict{
		Columns:   []clause.Column{{Name: "user_id"}, {Name: "movie_id"}},
		DoUpdates: clause.AssignmentColumns([]string{"rating_score", "time"}),
	}).CreateInBatches(ratings, 100)
	if result.Error != nil {
		return result.Error
	}
	return nil
}

// 查询电影的平均评分
func getMovieMeanRating(movieId uint, tx *gorm.DB, ctx context.Context) (float64, int, error) {
	var agg Agg
	result := tx.WithContext(ctx).Model(&Rating{}).
		Where("movie_id = ?", movieId).
		Select("AVG(rating_score) as avg_rating,COUNT(rating_score) as n_rate").
		Find(&agg)
	if result.Error != nil {
		return 0, 0, result.Error
	}
	return agg.AvgRating, agg.NRate, nil
}

// MovieRatingAgg 带 movie_id 的聚合结果，用于正确映射避免顺序错乱
type MovieRatingAgg struct {
	MovieID   uint    `gorm:"column:movie_id"`
	AvgRating float64 `gorm:"column:avg_rating"`
	NRate     int     `gorm:"column:n_rate"`
}

// 查询批次电影的平均评分，返回 map 避免 GROUP BY 顺序不确定问题
func getMovieMeanRatingBatch(movieId []int, tx *gorm.DB, ctx context.Context) (map[int]MovieRatingAgg, error) {
	var aggs []MovieRatingAgg
	result := tx.WithContext(ctx).Model(&Rating{}).
		Where("movie_id IN ?", movieId).
		Select("movie_id, AVG(rating_score) as avg_rating, COUNT(rating_score) as n_rate").
		Group("movie_id").
		Scan(&aggs)
	if result.Error != nil {
		return nil, result.Error
	}
	aggMap := make(map[int]MovieRatingAgg, len(aggs))
	for _, agg := range aggs {
		aggMap[int(agg.MovieID)] = agg
	}
	return aggMap, nil
}

type HistoryRate struct {
	Movie string    `json:"movie"`
	Rate  float32   `json:"rate"`
	Year  int       `json:"year"`
	Time  time.Time `json:"time"`
}

// 查看用户的历史评分（分页）
func GetHistoryRate(userId uint, tx *gorm.DB, offset, limit int) ([]HistoryRate, error) {
	var ratings []HistoryRate
	result := tx.Model(&Rating{}).
		Select(
			"movies.title as movie,"+
				"movies.year as year,"+
				"ratings.rating_score as rate,"+
				"ratings.time as time").
		Joins("left join movies on ratings.movie_id = movies.id").
		Where("ratings.user_id = ?", userId).
		Order("ratings.time desc").
		Offset(offset).
		Limit(limit).
		Find(&ratings)
	if errors.Is(result.Error, gorm.ErrRecordNotFound) {
		return ratings, nil
	}
	if result.Error != nil {
		return nil, result.Error
	}
	return ratings, nil
}
