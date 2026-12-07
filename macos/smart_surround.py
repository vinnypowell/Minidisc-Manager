"""Smart surround for the program: the pseudo 5.1 / 7.1 version that is made by separating the track (smart_engine.py runs inside the program;
numpy + ONNX Runtime + Deezer's Spleeter model that is part of the installation). Nothing is kept per track: the multichannel file the engine writes is
encoded at once and deleted by spatial_disc.spatial_prepare."""
import spatial


class SmartMixin:
    def smart_status(self):
        """{ready}: the separation tools and the model are in place."""
        try:
            import smart_engine                                       # imported here: the rest of the program must start even where numpy is missing
        except Exception as exc:
            return {'ready': False, 'why': 'The separation tools could not be loaded (%s).' % exc}
        ok, why = smart_engine.available()
        return {'ready': ok, 'why': why}

    def _smart_run(self, src, out, mode, progress=None, cancel=None):
        """Makes the pseudo `mode` ('5.1' | '7.1') WAV `out` from the stereo file `src`. progress(step, fraction 0..1). Raises spatial.SpatialError."""
        try:
            import smart_engine
        except Exception as exc:
            raise spatial.SpatialError('The separation tools could not be loaded (%s).' % exc)
        try:
            smart_engine.make(src, out, mode, progress, cancel)
        except smart_engine.EngineError as exc:
            raise spatial.SpatialError(str(exc))
        except MemoryError:
            raise spatial.SpatialError('There is not enough memory to separate this track (a very long file?).')
        except Exception as exc:
            raise spatial.SpatialError('Smart surround stopped: %s' % exc)
