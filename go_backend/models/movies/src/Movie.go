package src

import (
	"context"
	"fmt"
	"gorm.io/gorm"
)

type Movie struct {
	ID         uint        `gorm:"primary_key;auto_increment;uniqueIndex:idx_id_title_year"`
	Title      string      `gorm:"not null;index;uniqueIndex:idx_id_title_year"`
	Year       int         `gorm:"uniqueIndex:idx_id_title_year"`
	Genres     []Genre     `gorm:"many2many:genre_movies;"` //多对多两边都写
	Ratings    []Rating    //一对多，这边一
	Tags       []Tag       //一对多，这边一
	GTagScores []GTagScore //一对多，这边一
}

// 查询电影id
func GetMovieID(title string, tx *gorm.DB) (uint, error) {
	var id uint
	result := tx.Model(Movie{}).Where("title = ?", title).Select("id").First(&id)
	if result.Error != nil {
		return 0, result.Error
	}
	return id, nil
}

func getMovieID(title string, tx *gorm.DB) (uint, error) {
	var id uint
	result := tx.Model(Movie{}).Where("title like ?", title).Select("id").First(&id)
	if result.Error != nil {
		return 0, result.Error
	}
	return id, nil
}

// 查看电影评价评分
func MovieMeanRating(title string, tx *gorm.DB) (float64, error) {
	id, err := getMovieID(title, tx)
	if err != nil {
		return 0, fmt.Errorf("Movie id find error: %w", err)
	}
	avg, _, err := getMovieMeanRating(id, tx, context.Context(context.Background()))
	if err != nil {
		return 0, fmt.Errorf("Movie mean cal error: %w", err)
	}
	return avg, nil
}

// 查看电影信息,根据名称
func GetMovieByName(title string, tx *gorm.DB) (*Movie, error) {
	var movie Movie
	result := tx.Preload("Genres").
		Where("title like ?", "%"+title+"%").First(&movie)
	if result.Error != nil {
		return nil, fmt.Errorf("movie not found: %s.\t%v", title, result.Error)
	}
	return &movie, nil
}

// 得到电影信息通过id
func (Movie) GetMoviesById(ids []uint, tx *gorm.DB) ([]Movie, error) {
	var movies []Movie
	result := tx.Model(&Movie{}).Preload("Tags").Select("id, title, year").Where("id in ?", ids).Find(&movies)
	if result.Error != nil {
		return nil, fmt.Errorf("movie not found: %v.\t%v", ids, result.Error)
	}
	return movies, nil
}

// 查看电影是否存在
func MovieExists(ids []uint, db *gorm.DB) (bool, error) {
	var count int64
	result := db.Model(&Movie{}).Where("id in ?", ids).Count(&count)
	if result.Error != nil {
		return false, result.Error
	}
	return result.RowsAffected == int64(len(ids)), nil
}
