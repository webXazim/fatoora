use async_nats::jetstream::{self, stream};
use bytes::Bytes;
use docgen_runtime_config::NatsConfig;
use thiserror::Error;

#[derive(Clone)]
pub struct EventBus {
    jetstream: jetstream::Context,
    stream_name: String,
    subject_prefix: String,
}

#[derive(Debug, Error)]
pub enum EventBusError {
    #[error("NATS connection failed: {0}")]
    Connect(String),
    #[error("JetStream setup failed: {0}")]
    Setup(String),
    #[error("JetStream publish failed: {0}")]
    Publish(String),
    #[error("refusing to publish outside configured subject prefix: {0}")]
    Subject(String),
}

impl EventBus {
    pub async fn connect(config: &NatsConfig) -> Result<Self, EventBusError> {
        let client = async_nats::connect(config.url.clone())
            .await
            .map_err(|error| EventBusError::Connect(error.to_string()))?;
        let jetstream = jetstream::new(client.clone());

        jetstream
            .get_or_create_stream(stream::Config {
                name: config.stream_name.clone(),
                description: Some("Docgen durable runtime jobs".into()),
                subjects: vec![format!("{}.>", config.subject_prefix)],
                retention: stream::RetentionPolicy::Limits,
                storage: stream::StorageType::File,
                max_messages: config.max_messages,
                max_bytes: config.max_bytes,
                max_age: config.max_age,
                duplicate_window: config.duplicate_window,
                num_replicas: 1,
                ..Default::default()
            })
            .await
            .map_err(|error| EventBusError::Setup(error.to_string()))?;

        Ok(Self {
            jetstream,
            stream_name: config.stream_name.clone(),
            subject_prefix: config.subject_prefix.clone(),
        })
    }

    pub async fn ready(&self) -> Result<(), EventBusError> {
        self.jetstream
            .get_stream(&self.stream_name)
            .await
            .map(|_| ())
            .map_err(|error| EventBusError::Setup(error.to_string()))
    }

    pub async fn publish(&self, subject: &str, payload: Bytes) -> Result<(), EventBusError> {
        if subject != self.subject_prefix && !subject.starts_with(&format!("{}.", self.subject_prefix)) {
            return Err(EventBusError::Subject(subject.to_owned()));
        }
        self.jetstream
            .publish(subject.to_owned(), payload)
            .await
            .map_err(|error| EventBusError::Publish(error.to_string()))?
            .await
            .map_err(|error| EventBusError::Publish(error.to_string()))?;
        Ok(())
    }

    pub fn jetstream(&self) -> jetstream::Context {
        self.jetstream.clone()
    }

    pub fn stream_name(&self) -> &str {
        &self.stream_name
    }

    pub fn subject_prefix(&self) -> &str {
        &self.subject_prefix
    }

}
