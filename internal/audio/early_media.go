package audio

import (
	"context"
	"errors"
	"io"
	"strconv"
	"sync"
	"time"
)

// OpenEarlyMedia is called only after a call-bound authenticated lease. It
// shares the duplex reservation but never opens aplay or feeds an AP uplink.
// A physical early-media source is NOT enabled by merely having this adapter.
func (b *Bridge) OpenEarlyMedia(parent context.Context) (io.ReadCloser, error) {
	return b.openEarlyMediaWithStart(parent, startMU300EarlyCaptureWithSize)
}

type earlyCaptureStart func(context.Context) (io.ReadCloser, func(), error)
type earlyCaptureStartSized func(context.Context) (io.ReadCloser, int, func(), error)
type earlyCaptureStream struct {
	reader *io.PipeReader
	cancel context.CancelFunc
	done   chan struct{}
	once   sync.Once
}

func (s *earlyCaptureStream) Read(p []byte) (int, error) { return s.reader.Read(p) }
func (s *earlyCaptureStream) Close() error {
	s.once.Do(func() { s.cancel(); s.reader.Close() })
	<-s.done
	return nil
}
func (b *Bridge) openEarlyMedia(parent context.Context, start earlyCaptureStart) (io.ReadCloser, error) {
	return b.openEarlyMediaWithStart(parent, func(ctx context.Context) (io.ReadCloser, int, func(), error) {
		r, c, e := start(ctx)
		return r, 960 * 4, c, e
	})
}
func (b *Bridge) openEarlyMediaWithStart(parent context.Context, start earlyCaptureStartSized) (io.ReadCloser, error) {
	if !b.busy.CompareAndSwap(false, true) {
		return nil, errors.New("audio already owned")
	}
	downGain, _ := b.streamGains()
	ctx, cancel := context.WithCancel(parent)
	r, w := io.Pipe()
	stream := &earlyCaptureStream{reader: r, cancel: cancel, done: make(chan struct{})}
	go func() {
		defer close(stream.done)
		defer b.busy.Store(false)
		defer cancel()
		defer w.Close()
		captured, rawBytes, cleanup, err := start(ctx)
		if err != nil {
			w.CloseWithError(errors.New("early capture unavailable"))
			return
		}
		defer cleanup() // waits for process exit before releasing DSP/scene
		defer captured.Close()
		defer cancel()
		watchDone := make(chan struct{})
		go func() {
			select {
			case <-ctx.Done():
				captured.Close()
				r.Close()
			case <-watchDone:
			}
		}()
		defer close(watchDone)
		raw := make([]byte, rawBytes)
		var down *Downsampler
		if rawBytes != FrameBytes {
			down = NewDownsampler()
		}
		for {
			if _, err = io.ReadFull(captured, raw); err != nil {
				w.CloseWithError(errors.New("early capture ended"))
				return
			}
			if ctx.Err() != nil {
				return
			}
			var frame []byte
			if down == nil {
				frame = append([]byte(nil), raw...)
			} else {
				frame = down.Convert(raw)
			}
			b.DownlinkLimited.Add(downGain.apply(frame))
			if err = writeFull(w, frame); err != nil {
				return
			}
			b.TX.Add(1)
		}
	}()
	return stream, nil
}

func startMU300EarlyCaptureWithSize(ctx context.Context) (io.ReadCloser, int, func(), error) {
	if err := CheckTools(); err != nil {
		return nil, 0, nil, err
	}
	devices, err := Discover()
	if err != nil {
		return nil, 0, nil, err
	}
	stop := func() {
		clean, cancel := context.WithTimeout(context.Background(), 15*time.Second)
		defer cancel()
		_ = run(clean, "/usr/bin/mu300-voice", "audio", "stop")
	}
	if err = run(ctx, "/usr/bin/mu300-voice", "audio", "start", "dsp"); err != nil {
		stop()
		return nil, 0, nil, err
	}
	if err = run(ctx, "amixer", "-q", "-c", strconv.Itoa(devices.Card), "cset", "name=agdsp_access_en", "1"); err != nil {
		stop()
		return nil, 0, nil, err
	}
	capture, rawBytes := devices.CaptureCommand(ctx)
	reader, err := capture.StdoutPipe()
	if err != nil {
		stop()
		return nil, 0, nil, err
	}
	if err = capture.Start(); err != nil {
		reader.Close()
		stop()
		return nil, 0, nil, err
	}
	return reader, rawBytes, func() { _ = capture.Wait(); stop() }, nil
}
