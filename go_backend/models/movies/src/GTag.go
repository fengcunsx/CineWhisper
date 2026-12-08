package src

type GTag struct {
	ID         uint   `gorm:"primary_key;auto_increment"`
	Name       string `gorm:"unique;not null"`
	GTagScores []GTagScore
}
