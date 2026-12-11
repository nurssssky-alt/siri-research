import Foundation

// Half-precision conversion by bit manipulation.
//
// Swift's Float16 is unavailable on x86_64, and half the point of this lab is
// that the same Swift source builds for an Intel host and an A14 phone. Doing
// the conversion by hand keeps one code path for both, and makes the rounding
// explicit: this is IEEE-754 binary16, round-to-nearest-even, with subnormals,
// infinities and NaN preserved.

public enum Half {
    /// IEEE-754 binary16 bit pattern to Float.
    public static func toFloat(_ bits: UInt16) -> Float {
        let sign = UInt32(bits & 0x8000) << 16
        let exponent = UInt32(bits & 0x7C00) >> 10
        let fraction = UInt32(bits & 0x03FF)

        if exponent == 0 {
            if fraction == 0 {
                return Float(bitPattern: sign)
            }
            // Subnormal: renormalise into a Float.
            var mantissa = fraction
            var e: Int32 = -14
            while mantissa & 0x0400 == 0 {
                mantissa <<= 1
                e -= 1
            }
            mantissa &= 0x03FF
            let floatExp = UInt32(Int32(e) + 127) << 23
            return Float(bitPattern: sign | floatExp | (mantissa << 13))
        }
        if exponent == 0x1F {
            // Infinity or NaN.
            return Float(bitPattern: sign | 0x7F80_0000 | (fraction << 13))
        }
        let floatExp = (exponent + (127 - 15)) << 23
        return Float(bitPattern: sign | floatExp | (fraction << 13))
    }

    /// Float to IEEE-754 binary16 bit pattern, round-to-nearest-even.
    public static func fromFloat(_ value: Float) -> UInt16 {
        let f = value.bitPattern
        let sign = UInt16((f >> 16) & 0x8000)
        let exp = Int32((f >> 23) & 0xFF)
        let mantissa = f & 0x7F_FFFF

        if exp == 0xFF {
            // Inf / NaN: keep NaN payload non-zero.
            let frac = mantissa != 0 ? UInt16(0x0200) : 0
            return sign | 0x7C00 | frac
        }
        let unbiased = exp - 127
        if unbiased > 15 {
            return sign | 0x7C00  // overflow to infinity
        }
        if unbiased < -24 {
            return sign  // underflow to zero
        }
        if unbiased < -14 {
            // Subnormal half.
            let shift = UInt32(-unbiased - 14)
            var m = mantissa | 0x80_0000
            let totalShift = shift + 13
            let rounded = roundToEven(m, shift: totalShift)
            m = rounded
            return sign | UInt16(truncatingIfNeeded: m)
        }
        let halfExp = UInt32(unbiased + 15) << 10
        let rounded = roundToEven(mantissa, shift: 13)
        let combined = halfExp &+ rounded
        return sign | UInt16(truncatingIfNeeded: combined)
    }

    /// Round `value` right by `shift` bits, ties to even. Returns the shifted
    /// value including any carry into the exponent bits.
    private static func roundToEven(_ value: UInt32, shift: UInt32) -> UInt32 {
        guard shift > 0, shift < 32 else { return value >> shift }
        let truncated = value >> shift
        let remainder = value & ((1 << shift) - 1)
        let half = UInt32(1) << (shift - 1)
        if remainder > half || (remainder == half && (truncated & 1) == 1) {
            return truncated + 1
        }
        return truncated
    }
}

public extension Array where Element == Float {
    var asHalfBits: [UInt16] { map { Half.fromFloat($0) } }
}

public extension Array where Element == UInt16 {
    var asFloats: [Float] { map { Half.toFloat($0) } }
}
