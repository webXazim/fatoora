//! Private SDK work must never share the retained media or backup tree.
use std::path::{Path, PathBuf};
use crate::EngineError;

pub fn default_root() -> PathBuf {
    if cfg!(target_os="linux") { PathBuf::from("/dev/shm/docgen-zatca-private") }
    else { std::env::temp_dir().join("docgen-zatca-private") }
}

fn invalid(message: &str) -> EngineError { EngineError::Configuration(format!("private signing workspace: {message}")) }

pub async fn verify(root: &Path, artifacts: &Path) -> Result<(), EngineError> {
    if !root.is_absolute() { return Err(invalid("an absolute path is required")); }
    #[cfg(unix)] {
        use std::os::unix::fs::DirBuilderExt;
        std::fs::DirBuilder::new().recursive(true).mode(0o700).create(root)?;
    }
    #[cfg(not(unix))]
    tokio::fs::create_dir_all(root).await?;
    let metadata=tokio::fs::symlink_metadata(root).await?;
    if !metadata.is_dir() || metadata.file_type().is_symlink() { return Err(invalid("root must be a private directory, not a symlink")); }
    tokio::fs::create_dir_all(artifacts).await?;
    if let Ok(mut legacy)=tokio::fs::read_dir(artifacts.join("runtime-work")).await {
        if legacy.next_entry().await?.is_some() { return Err(invalid("legacy work remains in retained media; preserve signed evidence and recover private material before continuing")); }
    }
    let root=tokio::fs::canonicalize(root).await?;
    let artifacts=tokio::fs::canonicalize(artifacts).await?;
    if root.starts_with(&artifacts) || artifacts.starts_with(&root) { return Err(invalid("private work and retained media must be separate")); }
    #[cfg(target_os="linux")] {
        use std::os::unix::fs::{MetadataExt, PermissionsExt};
        let status=tokio::fs::read_to_string("/proc/self/status").await?;
        let uid=status.lines().find(|s|s.starts_with("Uid:")).and_then(|s|s.split_whitespace().nth(2)).and_then(|s|s.parse::<u32>().ok())
            .ok_or_else(||invalid("cannot verify effective owner"))?;
        if metadata.uid()!=uid || metadata.permissions().mode()&0o777!=0o700 { return Err(invalid("root must be owned by the worker with mode 0700")); }
        let mounts=tokio::fs::read_to_string("/proc/self/mounts").await?;
        if !on_tmpfs(&root,&mounts) { return Err(invalid("Linux signing work requires a dedicated tmpfs location")); }
    }
    Ok(())
}

#[cfg(any(target_os="linux",test))]
fn on_tmpfs(path: &Path, mounts: &str) -> bool {
    mounts.lines().filter_map(|line| {
        let mut fields=line.split_whitespace();fields.next()?;
        let point=fields.next()?.replace("\\040"," ").replace("\\011","\t").replace("\\012","\n").replace("\\134","\\");
        let kind=fields.next()?;let point=PathBuf::from(point);
        path.starts_with(&point).then_some((point.components().count(),kind=="tmpfs"))
    }).max_by_key(|v|v.0).is_some_and(|v|v.1)
}

pub async fn create(root: &Path, artifacts: &Path) -> Result<PathBuf, EngineError> {
    verify(root,artifacts).await?;
    let directory=root.join(uuid::Uuid::new_v4().to_string());
    #[cfg(unix)] {
        use std::os::unix::fs::DirBuilderExt;
        std::fs::DirBuilder::new().mode(0o700).create(&directory)?;
    }
    #[cfg(not(unix))]
    tokio::fs::create_dir(&directory).await?;
    Ok(directory)
}

pub async fn finish<T>(directory: &Path, result: Result<T,EngineError>) -> Result<T,EngineError> {
    if tokio::fs::remove_dir_all(directory).await.is_err() {
        return Err(invalid("cleanup failed; issuance is blocked until the private workspace is recovered"));
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn nested_disk_mount_cannot_hide_under_a_ram_parent() {
        let mounts="root / ext4 rw 0 0\ntmpfs /run tmpfs rw 0 0\nmedia /run/media ext4 rw 0 0\ntmpfs /private\\040work tmpfs rw 0 0\n";
        assert!(on_tmpfs(Path::new("/run/private/work"),mounts));
        assert!(!on_tmpfs(Path::new("/run/media/work"),mounts));
        assert!(!on_tmpfs(Path::new("/runtime/work"),mounts));
        assert!(on_tmpfs(Path::new("/private work/job"),mounts));
    }
}
