package src

import (
	"context"
	"errors"
	"fmt"
	"gorm.io/gorm"
	"strconv"
	"time"
)

type Theme struct {
	ID        uint      `gorm:"primaryKey;autoIncrement"`
	SessionID int       `gorm:"column:session_id;uniqueIndex:idx_theme_session_user,priority:1"` // -1=占位, >=0=已激活
	UserID    string    `gorm:"column:user_id;uniqueIndex:idx_theme_session_user,priority:2"`
	Theme     string    `gorm:"column:theme;size:255"`
	CreatedAt time.Time `gorm:"autoCreateTime"`
	UpdatedAt time.Time `gorm:"autoUpdateTime"`
	History   []ConversationHistory
}

func (Theme) TableName() string {
	return "theme"
}

type ThemeExhibit struct {
	ThemeID   uint      `gorm:"column:id"` // 或用 string + uuid
	SessionID uint      `gorm:"column:session_id;"`
	Theme     string    `gorm:"column:theme;size:255"`
	UpdatedAt time.Time `gorm:"autoUpdateTime"` // 每次更新自动刷新时间
}

type Conversation struct {
	Theme     string `json:"theme" gorm:"column:id"`             // 对话主题
	Title     string `json:"title" gorm:"column:theme;size:255"` // 对话标题
	UpdatedAt string `json:"updatedAt" gorm:"autoUpdateTime"`    // 更新时间（建议用 string 保持与前端一致）
}

// user_id & session_id & theme_id
type themeInfo struct {
	ID        uint   `gorm:"column:id"`
	SessionID string `gorm:"column:session_id;uniqueIndex:idx_theme_session_user,priority:1"`
	UserID    string `gorm:"column:user_id;uniqueIndex:idx_theme_session_user,priority:2"`
}

// GetMaxSessionID returns the max session_id for a user (excluding -1 placeholders)
func GetMaxSessionID(uid string, tx *gorm.DB, ctx context.Context) (int, error) {
	var maxSession int
	err := tx.WithContext(ctx).Model(&Theme{}).
		Where("user_id = ? AND session_id >= 0", uid).
		Select("COALESCE(MAX(session_id), -1)").
		Scan(&maxSession).Error
	return maxSession, err
}

// AllocateSessionID allocates a new session_id for user
func AllocateSessionID(uid string, tx *gorm.DB, ctx context.Context) (int, error) {
	maxSession, err := GetMaxSessionID(uid, tx, ctx)
	if err != nil {
		return 0, err
	}
	return maxSession + 1, nil
}

// GetSessionInfo returns userID, sessionID, themeID for a given themeID
func GetSessionInfo(themeID string, tx *gorm.DB, ctx context.Context) (string, int, uint, error) {
	var info themeInfo
	err := tx.WithContext(ctx).Table("theme").Select("id, user_id, session_id").Where(
		"id = ?", themeID).Scan(&info).Error
	if err != nil {
		return "", -1, 0, err
	}
	sessionID, _ := strconv.Atoi(info.SessionID)
	return info.UserID, sessionID, info.ID, nil
}

// UpdatePlaceholderSession updates a placeholder session=-1 to a real session_id
func UpdatePlaceholderSession(themeID uint, newSessionID int, tx *gorm.DB, ctx context.Context) (int64, error) {
	result := tx.WithContext(ctx).Model(&Theme{}).
		Where("id = ? AND session_id = ?", themeID, -1).
		Update("session_id", newSessionID)
	return result.RowsAffected, result.Error
}

// ResetPlaceholderSession resets session back to -1 (for rollback)
func ResetPlaceholderSession(themeID uint, tx *gorm.DB, ctx context.Context) error {
	return tx.WithContext(ctx).Model(&Theme{}).Where("id = ?", themeID).Update("session_id", -1).Error
}

func GetThemes(uid string, tx *gorm.DB, ctx context.Context) ([]Conversation, error) {
	var themes = []Conversation{}
	err := tx.WithContext(ctx).Model(&Theme{}).Where("theme.user_id = ?", uid).Order("theme.updated_at ASC").Find(&themes).Error
	if err != nil {
		return themes, err
	}
	return themes, nil
}

func GetSessionID(themeID string, tx *gorm.DB, ctx context.Context) (string, string, error) {
	var info themeInfo
	err := tx.WithContext(ctx).Table("theme").Select("user_id,session_id").Where(
		"id = ?", themeID).Scan(&info).Error
	if err != nil {
		return "", "", err
	}
	return info.UserID, info.SessionID, nil
}

func UpdateTheme(themeID uint, newName string, tx *gorm.DB, ctx context.Context) error {
	if newName == "" {
		return fmt.Errorf("theme name cannot be empty")
	}
	return tx.WithContext(ctx).Model(&Theme{}).Where("id = ?", themeID).Update("theme", newName).Error
}

func CreateTheme(name string, userID string, tx *gorm.DB, ctx context.Context) (Conversation, error) {
	if userID == "" {
		return Conversation{}, fmt.Errorf("userID is required")
	}

	// 查找用户是否有 session=-1 的 placeholder
	var existing Theme
	err := tx.WithContext(ctx).Model(&Theme{}).Where(
		"user_id = ? AND session_id = ?", userID, -1,
	).First(&existing).Error

	if err == nil {
		// 已有 placeholder，直接返回
		return Conversation{Theme: strconv.Itoa(int(existing.ID)), Title: existing.Theme, UpdatedAt: existing.UpdatedAt.String()}, nil
	}

	if !errors.Is(err, gorm.ErrRecordNotFound) {
		return Conversation{}, err
	}

	// 没有 placeholder，创建新的 session=-1 的 theme
	theme := Theme{
		SessionID: -1,
		UserID:    userID,
		Theme:     name,
	}

	if err := tx.WithContext(ctx).Create(&theme).Error; err != nil {
		return Conversation{}, fmt.Errorf("failed to create theme: %w", err)
	}

	return Conversation{Theme: strconv.Itoa(int(theme.ID)), Title: name, UpdatedAt: theme.CreatedAt.String()}, nil
}
