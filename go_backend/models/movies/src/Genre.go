package src

import "gorm.io/gorm"

type Genre struct {
	ID     uint    `gorm:"primary_key;AUTO_INCREMENT"`
	Name   string  `gorm:"unique;not null"`
	Movies []Movie `gorm:"many2many:Genre_Movies;"` // 多对多，这里自动建表
}

func GenreExist(name string, tx *gorm.DB) (bool, error) {
	var count int64
	result := tx.Model(&Genre{}).Where("name = ?", name).Count(&count)
	if result.Error != nil {
		return false, result.Error
	}
	return count > 0, nil
}
