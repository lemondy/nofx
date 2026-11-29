package api

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"net/http"
	"net/url"
	"os"
	"path/filepath"

	"github.com/gin-gonic/gin"
)

type fqShadowQuote struct {
	Status string  `json:"status"`
	Reason string  `json:"reason,omitempty"`
	Qty    float64 `json:"qty"`
}

type fqShadowQuotes struct {
	Entry *fqShadowQuote `json:"entry,omitempty"`
	Exit  *fqShadowQuote `json:"exit,omitempty"`
}

type fqShadowLeg struct {
	fqShadowQuotes
	NetUSDT *float64 `json:"net_usdt"`
}

// The observer may settle one leg before the seat. Expose its net result
// through the seat fields while retaining the quote-only leg response.
func (leg fqShadowLeg) MarshalJSON() ([]byte, error) {
	return json.Marshal(leg.fqShadowQuotes)
}

type fqShadowSeat struct {
	Original   string  `json:"original"`
	Alternate  *string `json:"alternate"`
	Replace    bool    `json:"replace"`
	Reason     string  `json:"reason,omitempty"`
	EntryState string  `json:"entry_state,omitempty"`
	ExitState  string  `json:"exit_state,omitempty"`
	Error      string  `json:"error,omitempty"`
	BudgetUSDT float64 `json:"budget_usdt"`
	Legs       struct {
		Original  *fqShadowLeg `json:"original,omitempty"`
		Alternate *fqShadowLeg `json:"alternate,omitempty"`
	} `json:"legs"`
	OriginalNetUSDT  *float64 `json:"original_net_usdt"`
	AlternateNetUSDT *float64 `json:"alternate_net_usdt"`
	PolicyDeltaUSDT  *float64 `json:"policy_delta_usdt"`
}

type fqShadowSignal struct {
	AsOf        string         `json:"as_of"`
	RunID       string         `json:"run_id"`
	PublishedAt float64        `json:"published_at"`
	DueAt       float64        `json:"due_at"`
	Status      string         `json:"status"`
	Cycle       string         `json:"cycle,omitempty"`
	Error       string         `json:"error,omitempty"`
	Seats       []fqShadowSeat `json:"seats"`
}

func (s *Server) handleFQLongShadow(c *gin.Context) {
	userID := c.GetString("user_id")
	if userID == "" {
		SafeUnauthorized(c)
		return
	}
	traderID := c.Param("id")
	if _, err := s.store.Trader().GetForUser(userID, traderID); err != nil {
		SafeNotFound(c, "Trader")
		return
	}
	// The desktop backend and the observer use the workspace as their working directory.
	path := filepath.Join("data", "research", "fq_long_shadow.sqlite")
	signals, err := readFQShadowSignals(c.Request.Context(), path, traderID)
	if err != nil {
		SafeInternalError(c, "Read long-side shadow observations", err)
		return
	}
	c.Header("Cache-Control", "private, no-store")
	c.JSON(http.StatusOK, gin.H{"available": len(signals) > 0, "signals": signals})
}

func readFQShadowSignals(ctx context.Context, path, traderID string) ([]fqShadowSignal, error) {
	signals := []fqShadowSignal{}
	if _, err := os.Stat(path); errors.Is(err, os.ErrNotExist) {
		return signals, nil
	} else if err != nil {
		return nil, err
	}
	abs, err := filepath.Abs(path)
	if err != nil {
		return nil, err
	}
	dsn := url.URL{Scheme: "file", Path: abs, RawQuery: "mode=ro&_pragma=busy_timeout(3000)"}
	db, err := sql.Open("sqlite", dsn.String())
	if err != nil {
		return nil, err
	}
	defer db.Close()
	// The observer may just have created the file and not yet initialized its table.
	var exists bool
	if err := db.QueryRowContext(ctx, "SELECT EXISTS(SELECT 1 FROM sqlite_schema WHERE type='table' AND name='signals')").Scan(&exists); err != nil {
		return nil, err
	}
	if !exists {
		return signals, nil
	}
	rows, err := db.QueryContext(ctx, `SELECT json_remove(payload, '$.account', '$.evidence')
		FROM signals WHERE trader=? ORDER BY as_of DESC`, traderID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var raw []byte
		var signal fqShadowSignal
		if err := rows.Scan(&raw); err != nil {
			return nil, err
		}
		if err := json.Unmarshal(raw, &signal); err != nil {
			return nil, err
		}
		if signal.Seats == nil {
			signal.Seats = []fqShadowSeat{}
		}
		for i := range signal.Seats {
			seat := &signal.Seats[i]
			if seat.OriginalNetUSDT == nil && seat.Legs.Original != nil {
				seat.OriginalNetUSDT = seat.Legs.Original.NetUSDT
			}
			if seat.AlternateNetUSDT == nil && seat.Legs.Alternate != nil {
				seat.AlternateNetUSDT = seat.Legs.Alternate.NetUSDT
			}
		}
		signals = append(signals, signal)
	}
	return signals, rows.Err()
}
