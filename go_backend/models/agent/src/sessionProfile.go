package src

import (
	"time"

	"gorm.io/datatypes"
)

// SessionProfile 会话画像表 - 存储每个会话的用户画像
type SessionProfile struct {
	ID          int            `gorm:"column:id;primaryKey;autoIncrement"`
	SessionID   int            `gorm:"column:session_id;index"`
	UserID      string         `gorm:"column:user_id;index"`
	ProfileTags datatypes.JSON `gorm:"column:profile_tags;type:jsonb;default:'{}'"`
	ProfileText string         `gorm:"column:profile_text;type:text;default:''"`
	CreatedAt   time.Time      `gorm:"column:created_at;autoCreateTime"`
	UpdatedAt   time.Time      `gorm:"column:updated_at;autoUpdateTime"`
}

func (SessionProfile) TableName() string {
	return "session_profile"
}
