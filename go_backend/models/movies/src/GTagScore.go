package src

type GTagScore struct {
	MovieId   uint    `gorm:"index;not null;uniqueIndex:idx_movie_gtag"`
	GTagId    uint    `gorm:"index;not null;uniqueIndex:idx_movie_gtag"`
	Relevance float64 `gorm:"not null"`

	Movie Movie `gorm:"foreignKey:MovieId;constraint:OnUpdate:CASCADE,OnDelete:CASCADE;"`
	GTag  GTag  `gorm:"foreignKey:GTagId;constraint:OnUpdate:CASCADE,OnDelete:CASCADE;"`
}
