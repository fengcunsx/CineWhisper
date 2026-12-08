package src

// Preference 用户偏好表
type Preference struct {
	ID      int     `gorm:"column:id;primaryKey;autoIncrement"`
	UserID  string  `gorm:"column:user_id;index"`
	GenreID int     `gorm:"column:genre_id;index"`
	Score   float64 `gorm:"column:score"`

	Genre Genre `gorm:"foreignKey:GenreID;constraint:OnUpdate:CASCADE,OnDelete:CASCADE"`
}

func (Preference) TableName() string {
	return "preference"
}
