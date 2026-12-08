package src

import (
	"gorm.io/gorm"
	"time"
)

type Tag struct {
	ID      uint   `gorm:"primary_key;auto_increment;uniqueIndex:idx_tag_id_movie_user"`
	UserID  uint   `gorm:"not null;index;uniqueIndex:idx_tag_id_movie_user"`
	MovieID uint   `gorm:"not null;index;uniqueIndex:idx_tag_id_movie_user"`
	Tag     string `gorm:"not null;type:text;uniqueIndex:idx_tag_id_movie_user"`
	Time    time.Time

	User  User  `gorm:"foreigner:UserID;constraint:OnUpdate:CASCADE,OnDelete:Cascade;"`
	Movie Movie `gorm:"foreigner:MovieID;constraint:OnUpdate:CASCADE,OnDelete:CASCADE;"`
}

// 添加用户自定义的标签
func AddTag(tag Tag, tx *gorm.DB) error {
	return tx.Create(&tag).Error
}

// 查询tag是否存在
func TagExist(tag Tag, tx *gorm.DB) (bool, error) {
	var count int64
	result := tx.Model(&Tag{}).
		Where("user_id = ? AND tag = ? AND movie_id = ?", tag.UserID, tag.Tag, tag.MovieID).
		Limit(1).
		Count(&count)
	if result.Error != nil {
		return false, result.Error
	}
	return count > 0, nil
}
