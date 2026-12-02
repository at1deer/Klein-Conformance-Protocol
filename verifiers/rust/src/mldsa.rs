//! ML-DSA-44 verification through the maintained `fips204` crate.
//!
//! A failure stays a failure. This module does not try another algorithm.

use fips204::ml_dsa_44;
use fips204::traits::{SerDes, Verifier};

const PUBLIC_LEN: usize = 1312;
const SIGNATURE_LEN: usize = 2420;

pub fn verify_mldsa44(public_key: &[u8], signature: &[u8], message: &[u8]) -> Result<bool, &'static str> {
    if public_key.len() != PUBLIC_LEN {
        return Err("public_key_length");
    }
    if signature.len() != SIGNATURE_LEN {
        return Err("signature_length");
    }
    let mut public_bytes = [0u8; PUBLIC_LEN];
    public_bytes.copy_from_slice(public_key);
    let mut signature_bytes = [0u8; SIGNATURE_LEN];
    signature_bytes.copy_from_slice(signature);
    let key = ml_dsa_44::PublicKey::try_from_bytes(public_bytes)?;
    Ok(key.verify(message, &signature_bytes, &[]))
}

#[cfg(test)]
mod tests {
    use super::verify_mldsa44;

    #[test]
    fn a_short_key_is_refused() {
        let error = verify_mldsa44(&[0; 32], &[0; 2420], b"payload").unwrap_err();
        assert_eq!(error, "public_key_length");
    }
}
