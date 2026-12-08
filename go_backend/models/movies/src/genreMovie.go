package src

// GenreMovie 电影-类型关联表（中间表）
type GenreMovie struct {
	GenreID int `gorm:"column:genre_id;primaryKey"`
	MovieID int `gorm:"column:movie_id;primaryKey"`
}

func (GenreMovie) TableName() string {
	return "genre_movies"
}
