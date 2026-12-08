package src

import (
	"time"

	"gorm.io/gorm"
)

type Comment struct {
	ID      uint      `gorm:"primaryKey"`
	UserID  uint      `gorm:"not null;index"`
	MovieID uint      `gorm:"not null;index"`
	Content string    `gorm:"not null;type:text"`
	Time    time.Time `gorm:"not null"`

	User  User  `gorm:"foreignKey:UserID;constraint:OnUpdate:CASCADE,OnDelete:CASCADE"`
	Movie Movie `gorm:"foreignKey:MovieID;constraint:OnUpdate:CASCADE,OnDelete:CASCADE"`
}

// 添加评论
func AddComment(comment *Comment, tx *gorm.DB) error {
	return tx.Create(comment).Error
}

// 获取电影的评论列表
func GetComments(movieID uint, tx *gorm.DB, offset, limit int) ([]Comment, error) {
	var comments []Comment
	result := tx.Preload("User").
		Where("movie_id = ?", movieID).
		Order("time desc").
		Offset(offset).
		Limit(limit).
		Find(&comments)
	return comments, result.Error
}

// 获取评论总数
func GetCommentCount(movieID uint, tx *gorm.DB) (int64, error) {
	var count int64
	result := tx.Model(&Comment{}).Where("movie_id = ?", movieID).Count(&count)
	return count, result.Error
}
