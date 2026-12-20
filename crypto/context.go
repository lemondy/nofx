package crypto

import (
	"encoding/base64"
	"encoding/json"
	"errors"
)

func (cs *CryptoService) DecryptSensitiveDataForUser(payload *EncryptedPayload, userID string) (string, error) {
	if payload == nil || userID == "" {
		return "", errors.New("missing authenticated context")
	}
	aad, err := base64.RawURLEncoding.DecodeString(payload.AAD)
	if err != nil {
		return "", err
	}
	var data AADData
	if err := json.Unmarshal(aad, &data); err != nil {
		return "", err
	}
	if data.UserID != userID {
		return "", errors.New("encrypted payload belongs to another user")
	}
	// DecryptSensitiveData delegates to DecryptPayload, which checks and records
	// the payload digest in cs.replay atomically across both entry points.
	return cs.DecryptSensitiveData(payload)
}
