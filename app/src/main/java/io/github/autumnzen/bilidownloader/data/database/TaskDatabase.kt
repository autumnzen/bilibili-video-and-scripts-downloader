package io.github.autumnzen.bilidownloader.data.database

import android.content.Context
import androidx.room.*
import androidx.room.migration.Migration
import androidx.sqlite.db.SupportSQLiteDatabase
import kotlinx.coroutines.flow.Flow

@Entity(tableName = "download_tasks")
data class DownloadTaskEntity(
    @PrimaryKey val id: String,
    val sourceUrl: String,
    val title: String,
    val status: String,
    val stage: String,
    val percent: Int,
    val bytesDownloaded: Long,
    val bytesTotal: Long?,
    val outputTreeUri: String?,
    val outputFileUri: String?,
    val loginMethod: String?,
    val cookieIsLogin: Boolean,
    val errorCode: String?,
    val errorMessage: String?,
    val createdAt: Long,
    val updatedAt: Long,
)

@Entity(tableName = "stream_chunks", primaryKeys = ["taskId", "stream", "chunkIndex"])
data class StreamChunkEntity(
    val taskId: String,
    val stream: String,
    val chunkIndex: Int,
    val startByte: Long,
    val endByte: Long,
    val downloadedBytes: Long,
    val completed: Boolean,
    val retries: Int,
)

@Entity(tableName = "download_results")
data class DownloadResultEntity(
    @PrimaryKey val id: String,
    val taskId: String,
    val kind: String,
    val name: String,
    val uri: String,
    val mimeType: String,
    val bytes: Long,
    val createdAt: Long,
)

@Dao
interface DownloadTaskDao {
    @Query("SELECT * FROM download_tasks ORDER BY updatedAt DESC")
    fun observeAll(): Flow<List<DownloadTaskEntity>>

    @Query("SELECT * FROM download_tasks WHERE id = :id")
    suspend fun find(id: String): DownloadTaskEntity?

    @Upsert
    suspend fun upsert(task: DownloadTaskEntity)
}

@Dao
interface StreamChunkDao {
    @Query("SELECT * FROM stream_chunks WHERE taskId = :taskId AND stream = :stream ORDER BY chunkIndex")
    suspend fun find(taskId: String, stream: String): List<StreamChunkEntity>

    @Upsert
    suspend fun upsert(chunk: StreamChunkEntity)
}

@Dao
interface DownloadResultDao {
    @Query("SELECT * FROM download_results ORDER BY createdAt DESC")
    fun observeAll(): Flow<List<DownloadResultEntity>>

    @Upsert
    suspend fun upsert(result: DownloadResultEntity)

    @Query("DELETE FROM download_results WHERE id = :id")
    suspend fun delete(id: String)
}

@Database(entities = [DownloadTaskEntity::class, StreamChunkEntity::class, DownloadResultEntity::class], version = 2, exportSchema = true)
abstract class TaskDatabase : RoomDatabase() {
    abstract fun tasks(): DownloadTaskDao
    abstract fun chunks(): StreamChunkDao
    abstract fun results(): DownloadResultDao

    companion object {
        private val MIGRATION_1_2 = object : Migration(1, 2) {
            override fun migrate(db: SupportSQLiteDatabase) {
                db.execSQL(
                    """CREATE TABLE IF NOT EXISTS download_results (
                        id TEXT NOT NULL PRIMARY KEY,
                        taskId TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        name TEXT NOT NULL,
                        uri TEXT NOT NULL,
                        mimeType TEXT NOT NULL,
                        bytes INTEGER NOT NULL,
                        createdAt INTEGER NOT NULL
                    )""".trimIndent(),
                )
            }
        }

        fun create(context: Context): TaskDatabase = Room.databaseBuilder(context, TaskDatabase::class.java, "tasks.db")
            .addMigrations(MIGRATION_1_2)
            .build()
    }
}
