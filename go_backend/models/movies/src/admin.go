package src

import (
	"gorm.io/gorm"
)

// 管理员
type Admin struct {
}

// 添加电影
func AddMovie(tx *gorm.DB, movies ...Movie) error {
	result := tx.CreateInBatches(movies, len(movies))
	if result.Error != nil {
		return result.Error
	}
	return nil
}
