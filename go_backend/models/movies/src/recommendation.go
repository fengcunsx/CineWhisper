package src

import (
	"context"
	"time"

	"gorm.io/gorm"
)

type Recommendation struct {
	ID      uint    `gorm:"primary_key;AUTO_INCREMENT"`
	UserID  uint    `gorm:"not null:uniqueIndex:idx_user_movie"`
	MovieID uint    `gorm:"not null:uniqueIndex:idx_user_movie"`
	Score   float64 `gorm:"not null"`

	User  User  `gorm:"foreignKey:UserID;constraint:OnUpdate:CASCADE,OnDelete:CASCADE;"`
	Movie Movie `gorm:"foreignKey:MovieID;constraint:OnUpdate:CASCADE,OnDelete:CASCADE;"`
}

// MovieRecommendation 电影推荐记录
type MovieRecommendation struct {
	UserID       uint      `gorm:"column:user_id;not null;index:idx_user_rating,priority:1"` // 用户ID
	MovieID      *uint     `gorm:"column:movie_id"`                                          // 电影ID（允许为空）
	Rating       *float32  `gorm:"column:rating;index:idx_user_rating,priority:2"`           // 预测/实际评分（允许为空）
	MovieRank    uint      `gorm:"column:movie_rank;not null"`                               // 电影在这个用户推荐列表中的排名
	ModelVersion string    `gorm:"column:model_version;not null;type:text"`                  // 使用的模型版本
	GenTime      time.Time `gorm:"column:gen_time;not null;index"`                           // 生成时间

	// 如果你需要 GORM 默认的 ID、CreatedAt 等字段，可以在这里嵌入
	// gorm.Model   // 会自动包含 ID, CreatedAt, UpdatedAt, DeletedAt
}

// TableName 指定表名（如果表名和结构体名不遵循 GORM 默认命名规则）
func (MovieRecommendation) TableName() string {
	return "movierecommendation"
}

// 查询用户可能感兴趣的电影，直接查表
// offset: 偏移量（从0开始），用于分页
func MaybeInterested(K int, offset int, userId uint, db *gorm.DB, ctx context.Context) ([]int, error) {
	ctx, cancel := context.WithTimeout(ctx, time.Second*60)
	defer cancel()
	ids := make([]int, K)
	err := db.WithContext(ctx).Model(MovieRecommendation{}).
		Where("user_id = ?", userId).
		Order("rating desc").
		Select("movie_id").
		Limit(K).
		Offset(offset).
		Pluck("movie_id", &ids).Error
	if err != nil {
		return nil, err
	}
	return ids, nil
}

type Top struct {
	GenreID uint      `gorm:"column:genre_id;primaryKey;not null"`
	Rank    uint      `gorm:"column:rank;primaryKey;not null"` // 排名，通常从 1 开始
	MovieID uint      `gorm:"column:movie_id;not null;index"`  // 电影ID
	Time    time.Time `gorm:"column:time;not null;index"`      // 榜单生成/统计时间

	// 可选：如果需要自动维护 CreatedAt / UpdatedAt
	// gorm.Model
}

// TableName 显式指定表名（因为表名是 "top"，比较特殊）
func (Top) TableName() string {
	return "top"
}

// ColdStart 冷启动推荐
// offset: 偏移量（从0开始），用于分页
func ColdStart(K int, offset int, db *gorm.DB, ctx context.Context) ([]int, error) {
	ctx, cancel := context.WithTimeout(ctx, time.Second*60)
	defer cancel()
	ids := make([]int, K)
	err := db.WithContext(ctx).Model(Top{}).
		Select("movie_id").
		Order("rank asc").
		Limit(K).
		Offset(offset).
		Pluck("movie_id", &ids).Error
	if err != nil {
		return nil, err
	}
	return ids, nil
}
