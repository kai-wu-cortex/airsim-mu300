package audio

import (
	"context"
	"encoding/binary"
	"math"
	"slices"
	"testing"
)

func TestDiscoverUsesNames(t *testing.T) {
	for _, card := range []string{"0", "1"} {
		d, e := ParseDevices(" "+card+" [sprdphonesc2730]: sprdphone-sc273\n", card+"-16: FE_ST_DUMP (*)\n"+card+"-53: FE_ST_VOICE_PCM_P (*)\n")
		if e != nil || d.Capture != "hw:"+card+",16" {
			t.Fatalf("%+v %v", d, e)
		}
	}
}
func TestCaptureCommandDefaultMode(t *testing.T) {
	t.Setenv("AIRSIM_VOICE_CAPTURE", "")
	d, err := ParseDevices(" 0 [sprdphoneums963]: sprdphone-ums963\n", "0-9: FE_ST_VOICE_C (*)\n0-16: FE_ST_DUMP (*)\n0-18: FE_ST_VOICE_PCM_P (*)\n")
	if err != nil {
		t.Fatalf("ParseDevices failed: %v", err)
	}
	if d.UseVoiceCapture() {
		t.Fatal("expected UseVoiceCapture() to be false when env is unset")
	}
	cmd, rawBytes := d.CaptureCommand(context.Background())
	if rawBytes != 960*4 {
		t.Fatalf("expected 3840 rawBytes, got %d", rawBytes)
	}
	want := []string{"arecord", "--fatal-errors", "-q", "-D", "hw:0,16", "-t", "raw", "-f", "S16_LE", "-r", "48000", "-c", "2", "--period-size=960", "--buffer-size=5760"}
	if !slices.Equal(cmd.Args, want) {
		t.Fatalf("unexpected default CaptureCommand args: %v (want %v)", cmd.Args, want)
	}
}
func TestDiscoverVoiceCaptureMode(t *testing.T) {
	t.Setenv("AIRSIM_VOICE_CAPTURE", "1")
	d, err := ParseDevices(" 0 [sprdphoneums963]: sprdphone-ums963\n", "0-9: FE_ST_VOICE_C (*)\n0-18: FE_ST_VOICE_PCM_P (*)\n")
	if err != nil {
		t.Fatalf("expected ParseDevices to succeed without FE_ST_DUMP when AIRSIM_VOICE_CAPTURE=1: %v", err)
	}
	if !d.UseVoiceCapture() || d.VoiceCapture != "hw:0,9" || d.Playback != "hw:0,18" {
		t.Fatalf("unexpected voice capture devices: %+v", d)
	}
	cmd, rawBytes := d.CaptureCommand(context.Background())
	if rawBytes != FrameBytes {
		t.Fatalf("expected FrameBytes (%d), got %d", FrameBytes, rawBytes)
	}
	want := []string{"arecord", "--fatal-errors", "-q", "-D", "hw:0,9", "-t", "raw", "-f", "S16_LE", "-r", "8000", "-c", "1", "--period-size=160", "--buffer-size=960"}
	if !slices.Equal(cmd.Args, want) {
		t.Fatalf("unexpected voice CaptureCommand args: %v (want %v)", cmd.Args, want)
	}
	if _, err := ParseDevices(" 0 [sprdphoneums963]: sprdphone-ums963\n", "0-16: FE_ST_DUMP (*)\n0-18: FE_ST_VOICE_PCM_P (*)\n"); err == nil {
		t.Fatal("expected ParseDevices error when FE_ST_VOICE_C is missing with AIRSIM_VOICE_CAPTURE=1")
	}
}
func TestResamplerContinuity(t *testing.T) {
	in := make([]byte, 3840*3)
	for i := 0; i < len(in)/4; i++ {
		v := uint16(int16(12000 * math.Sin(2*math.Pi*1000*float64(i)/48000)))
		binary.LittleEndian.PutUint16(in[i*4:], v)
	}
	a := NewDownsampler().Convert(in)
	d := NewDownsampler()
	var b []byte
	for i := 0; i < len(in); i += 3840 {
		b = append(b, d.Convert(in[i:i+3840])...)
	}
	if string(a) != string(b) || len(a) != 960 {
		t.Fatal("framing or history lost")
	}
}
func TestAntiAliasing(t *testing.T) {
	energy := func(hz float64) float64 {
		d := NewDownsampler()
		raw := make([]byte, 48000*4)
		for i := 0; i < 48000; i++ {
			binary.LittleEndian.PutUint16(raw[i*4:], uint16(int16(16000*math.Sin(2*math.Pi*hz*float64(i)/48000))))
		}
		p := d.Convert(raw)
		var power float64
		for i := 320; i < len(p); i += 2 {
			v := float64(int16(binary.LittleEndian.Uint16(p[i:])))
			power += v * v
		}
		return power
	}
	if energy(6000)/energy(1000) > 0.001 {
		t.Fatal("insufficient alias rejection")
	}
}
func TestUplinkFrameSize(t *testing.T) {
	u := &Upsampler{}
	if len(u.Convert(make([]byte, 320))) != 640 {
		t.Fatal("wrong uplink duration")
	}
}
