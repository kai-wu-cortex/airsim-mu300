package audio

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"regexp"
	"strconv"
	"strings"
)

type Devices struct {
	Card                            int
	Capture, VoiceCapture, Playback string
}

var cardPattern = regexp.MustCompile(`(?m)^\s*(\d+)\s+\[sprdphone[^\]]*\]`)
var pcmPattern = regexp.MustCompile(`(?m)^(\d+)-(\d+):\s+(\S+)`)

func useVoiceCaptureEnv() bool {
	return os.Getenv("AIRSIM_VOICE_CAPTURE") == "1"
}

func (d Devices) UseVoiceCapture() bool {
	return useVoiceCaptureEnv() && d.VoiceCapture != ""
}

// CaptureCommand returns the ALSA capture command and per-20ms raw frame byte count.
func (d Devices) CaptureCommand(ctx context.Context) (*exec.Cmd, int) {
	if d.UseVoiceCapture() {
		return exec.CommandContext(ctx, "arecord", "--fatal-errors", "-q", "-D", d.VoiceCapture, "-t", "raw", "-f", "S16_LE", "-r", "8000", "-c", "1", "--period-size=160", "--buffer-size=960"), FrameBytes
	}
	return exec.CommandContext(ctx, "arecord", "--fatal-errors", "-q", "-D", d.Capture, "-t", "raw", "-f", "S16_LE", "-r", "48000", "-c", "2", "--period-size=960", "--buffer-size=5760"), 960 * 4
}

func ParseDevices(cards, pcm string) (Devices, error) {
	m := cardPattern.FindStringSubmatch(cards)
	if m == nil {
		return Devices{}, fmt.Errorf("MU300 sound card not registered")
	}
	card, _ := strconv.Atoi(m[1])
	d := Devices{Card: card}
	for _, m := range pcmPattern.FindAllStringSubmatch(pcm, -1) {
		c, _ := strconv.Atoi(m[1])
		if c != card {
			continue
		}
		n, _ := strconv.Atoi(m[2])
		switch strings.TrimSpace(m[3]) {
		case "FE_ST_DUMP":
			d.Capture = fmt.Sprintf("hw:%d,%d", card, n)
		case "FE_ST_VOICE_C":
			d.VoiceCapture = fmt.Sprintf("hw:%d,%d", card, n)
		case "FE_ST_VOICE_PCM_P":
			d.Playback = fmt.Sprintf("hw:%d,%d", card, n)
		}
	}
	captureOK := d.Capture != ""
	if useVoiceCaptureEnv() {
		captureOK = d.VoiceCapture != ""
	}
	if !captureOK || d.Playback == "" {
		return d, fmt.Errorf("MU300 call PCM endpoints missing")
	}
	return d, nil
}
func Discover() (Devices, error) {
	c, e := os.ReadFile("/proc/asound/cards")
	if e != nil {
		return Devices{}, e
	}
	p, e := os.ReadFile("/proc/asound/pcm")
	if e != nil {
		return Devices{}, e
	}
	return ParseDevices(string(c), string(p))
}
