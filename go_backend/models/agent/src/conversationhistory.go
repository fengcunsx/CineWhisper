package src

import (
	"context"
	"database/sql/driver"
	"fmt"
	"gorm.io/gorm"

	"movieAGI/go_backend/models/movies/src"
)

type Role string

// 建议把所有可能的值定义成常量，便于使用和避免拼写错误
const (
	RoleUser Role = "User"
	RoleAI   Role = "AI"
)

func (r Role) String() string {
	return string(r)
}

// 当使用自定义的类型的时候，一定要实现value和scan
func (r *Role) Scan(value interface{}) error {
	if value == nil {
		*r = ""
		return nil
	}

	switch v := value.(type) {
	case string:
		*r = Role(v)
	case []byte:
		*r = Role(string(v))
	default:
		return fmt.Errorf("cannot scan Role from %T", value)
	}
	return nil
}

func (r Role) Value() (driver.Value, error) {
	return string(r), nil
}

type ConversationHistory struct {
	ID      string `gorm:"column:id;primaryKey;type:varchar"`
	ThemeID int    `gorm:"column:theme_id;index"`
	Message string `gorm:"column:message;type:text"`
	Role    string `gorm:"column:role;type:roleenum"` // ← 这里指定数据库类型名
	Idx     int    `gorm:"column:idx"`
	Tag     bool   `gorm:"column:tag"`

	Theme Theme `gorm:"foreignKey:ThemeID;constraint:OnUpdate:CASCADE,OnDelete:CASCADE"`
}
type ChatMessage struct {
	ID        string                `json:"id" gorm:"column:id"`                     // 消息唯一 ID（建议用 UUID）
	Role      string                `json:"role" gorm:"column:role;type:roleenum"`   // "user" 或 "assistant"
	Content   string                `json:"content" gorm:"column:message;type:text"` // 消息内容
	Timestamp string                `json:"timestamp" gorm:"column:idx"`             // 时间戳（建议 ISO 8601 格式）
	ThemeID   uint                  `json:"themeId,omitempty" gorm:"-"`              // 前端需要更新的 theme_id
	Movies    []src.MovieInfoStruct `json:"movies,omitempty" gorm:"-"`               // 推荐的电影详情列表
}

func (ConversationHistory) TableName() string {
	return "conversationhistory" // 这里指定数据库中的实际表名
}

type MessagesRole struct {
	Message string `gorm:"column:message"`
	Role    string `gorm:"column:role"` // ← 这里指定数据库类型名
}

// 获取一个theme的全部消息
func GetSessionHistory(
	themeID uint,
	tx *gorm.DB, ctx context.Context,
) ([]ChatMessage, error) {

	var history = []ChatMessage{}

	err := tx.WithContext(ctx).
		//Model(&ConversationHistory{}).
		Table("conversationhistory").
		Select("id,message, role,idx").
		Where(
			"theme_id = ? AND tag = ?",
			themeID, false,
		).
		Order("idx ASC").
		Scan(&history).Error

	if err != nil {
		return nil, err
	}
	return history, nil
}
