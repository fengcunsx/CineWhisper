package src

import (
	"gorm.io/datatypes"
)

// UserProfile 用户画像表
type UserProfile struct {
	ID          string         `gorm:"column:id;primaryKey;type:varchar"`
	UserID      int            `gorm:"column:user_id;index"`
	UserProfile string         `gorm:"column:userprofile;type:text;default:'这是一个未知的新用户'"`
	ProfileTags datatypes.JSON `gorm:"column:profile_tags;type:jsonb;default:'{}'"`
}

func (UserProfile) TableName() string {
	return "user_profile"
}
